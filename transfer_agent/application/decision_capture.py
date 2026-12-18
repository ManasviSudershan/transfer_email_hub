"""Port of DecisionCapture.cs. Tasks 6.3 and 6.5. An evaluator's reply to a packet (its token has already been verified):

 1. the lines are read (regex first; a model only when there is no line to read), checked against the packet and the BU catalogue, and saved as PROPOSED;
 2. everything proposed is READ BACK to the evaluator, who must reply CONFIRM (corrections replace single lines);
 3. only CONFIRM makes the decisions final: the courses become APPROVED / ELECTIVE / DENIED, an approval is stored as a reusable BU decision (the next
    student with the same course gets it applied without anyone being asked), a question is passed to the student, and when nothing is left the case
    becomes READY_TO_POST.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from transfer_agent.domain.decisions import decision_token, mailto_link, reply_parser
from transfer_agent.domain.decisions.idecision_interpreter import IDecisionInterpreter
from transfer_agent.domain.decisions.reply_parser import PacketItemInfo
from transfer_agent.domain.equivalency.equivalency_lookup import CourseCode
from transfer_agent.domain.rules.credit_conversion import format_credits
from transfer_agent.domain.routing import subject_tags
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.course_repository import CourseMatchRow, CourseRepository
from transfer_agent.data.repositories.decision_repository import DecisionRecord, DecisionRepository
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository, SenderIdentity
from transfer_agent.data.repositories.llm_usage_repository import LlmUsageRepository, LlmUsageRow
from transfer_agent.data.repositories.packet_repository import PacketItem, PacketRecord, PacketRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import InboundMessage, OutboundMessage
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CaptureResult:
    case_id: str
    outcome: str
    folder_key: str


def _first_name(name: str | None) -> str:
    parts = [p for p in (name or "").split(" ") if p != ""]
    return parts[0] if parts else ""


class DecisionCapture:
    def __init__(self, packets: PacketRepository, decisions: DecisionRepository, courses: CourseRepository, cases: CaseRepository,
                 identities: IdentityRepository, catalog: CatalogRepository, rules: RulesConfigRepository, equivalencies: EquivalencyRepository,
                 documents: DocumentRepository, requests: SyllabusRequestRepository, templates: EmailTemplateRepository, sender: GuardedMailSender,
                 interpreter: IDecisionInterpreter | None = None, status_notifier: Any = None, usage_log: LlmUsageRepository | None = None,
                 mail_options: MailOptions | None = None) -> None:
        """status_notifier: an IStatusNotifier (transfer_agent.application.status_stage)."""
        self._packets = packets
        self._decisions = decisions
        self._courses = courses
        self._cases = cases
        self._identities = identities
        self._catalog = catalog
        self._rules = rules
        self._equivalencies = equivalencies
        self._documents = documents
        self._requests = requests
        self._templates = templates
        self._sender = sender
        self._interpreter = interpreter
        self._status_notifier = status_notifier
        self._usage_log = usage_log
        self._mail_options = mail_options

    def handle(self, m: InboundMessage) -> CaptureResult:
        parsed_token = decision_token.parse(subject_tags.find_decision_token(m.subject))
        packet = self._packets.get(parsed_token.packet_id)
        the_case = self._cases.find(packet.case_id)
        if packet.status != "open":
            # correctly signed, so genuine: explain, change nothing
            if packet.status == "decided":
                message = "These decisions were already confirmed, so your reply changed nothing. If something has to change, please contact Credit Evaluation staff."
            else:
                message = "This packet has been replaced by a newer one (the case changed after it was sent), so your reply changed nothing. Please answer the newest email about this case."
            tn = self._templates.get("decision_notice")
            rendered_notice = template_renderer.render(tn.subject_template, tn.text_template, tn.html_template, {
                "subject": _reply_subject(m.subject), "evaluator_name": packet.evaluator_name or "colleague", "message": message, "case_id": the_case.case_id})
            notice = self._sender.send(OutboundMessage(m.from_address, rendered_notice.subject, rendered_notice.text, rendered_notice.html,
                                                       in_reply_to=m.message_id, references=[*m.references, m.message_id]),
                                       "decision_notice", the_case.case_id)
            return CaptureResult(packet.case_id, f"reply to a packet that is {packet.status}: nothing changed; {'evaluator told' if notice.sent else 'note NOT sent'}",
                                 "evaluator_replies")

        item_rows = self._packets.get_items(packet.packet_id)
        rows_by_id = {r.course_id: r for r in self._courses.get_for_matching(packet.case_id)}
        infos = [PacketItemInfo(i.item_no, rows_by_id[i.course_id].code or "?", rows_by_id[i.course_id].title, rows_by_id[i.course_id].credits_bu) for i in item_rows]
        marker = next((r.value for r in self._rules.get_all() if r.key == "program.group_c.marker"), None) or ""
        bu_catalog = [(c.code, c.credits, len(marker) > 0 and marker.lower() in (c.requirement_type or "").lower()) for c in self._catalog.get_bu_catalog()]

        reply = reply_parser.parse(m.text_body)
        if reply.is_confirm:
            return self._confirm(m, packet, the_case, item_rows, rows_by_id, infos)

        lines: Sequence[Any] = reply.lines
        errors = [f'Could not read: "{_trim(u)}"' for u in reply.unreadable]
        from_text = False
        if len(lines) == 0 and len(reply.unreadable) == 0 and self._interpreter is not None and len(reply_parser.own_text(m.text_body)) > 0:
            try:
                read = self._interpreter.interpret(reply_parser.own_text(m.text_body), infos)
                lines = read.lines
                if self._usage_log is not None and read.model is not None:
                    self._usage_log.record(LlmUsageRow(packet.case_id, "interpret", read.model, read.input_tokens, read.output_tokens, read.cached_tokens,
                                                       int(read.elapsed.total_seconds() * 1000), None))
                from_text = len(lines) > 0
            except Exception:
                log.warning("Reading the free-text reply of %s failed.", packet.case_id, exc_info=True)

        check = reply_parser.validate(lines, infos, bu_catalog)
        errors.extend(check.errors)
        if len(check.decisions) == 0 and len(errors) == 0:
            errors.append('We could not find a decision in your reply. Answer with one line per course, for example "C1: APPROVE CAS CS 112".')
        if len(check.decisions) > 0:
            self._decisions.save_proposed(packet.packet_id, [
                (next(i for i in item_rows if i.item_no == d.item_no).course_id, d.item_no, d.action.name, d.bu_course, d.credits, d.text)
                for d in check.decisions], "llm" if from_text else "regex", m.message_id)

        proposed = self._decisions.get(packet.packet_id, "proposed")
        confirmed = self._decisions.get(packet.packet_id, "confirmed")
        sent = self._send(m, packet, the_case, _describe(proposed, infos), errors, _waiting(infos, proposed, confirmed), False, from_text, [])
        return CaptureResult(packet.case_id, f"{len(proposed)} decision(s) read ({'free text' if from_text else 'lines'}), {len(errors)} line(s) not usable; {sent}",
                             "evaluator_replies")

    def _confirm(self, m: InboundMessage, packet: PacketRecord, the_case: CaseRecord, item_rows: Sequence[PacketItem],
                 rows_by_id: Mapping[int, CourseMatchRow], infos: Sequence[PacketItemInfo]) -> CaptureResult:
        proposed = self._decisions.get(packet.packet_id, "proposed")
        if len(proposed) == 0:
            confirmed_before = self._decisions.get(packet.packet_id, "confirmed")
            sent_none = self._send(m, packet, the_case, [], ["There is nothing waiting for confirmation."], _waiting(infos, [], confirmed_before), False, False, [])
            return CaptureResult(packet.case_id, f"CONFIRM with nothing to confirm; {sent_none}", "evaluator_replies")

        self._decisions.confirm(packet.packet_id)
        notes: list[str] = []
        applied: list[DecisionRecord] = []
        student = None if the_case.bu_id is None else self._identities.find_by_bu_id(the_case.bu_id)

        for d in proposed:
            row = rows_by_id[d.course_id]
            if row.status != "WITH_EVALUATOR":
                notes.append(f"C{d.item_no} ({row.code}) was already decided by someone else, so your decision was recorded but not applied.")
                continue
            applied.append(d)
            if d.action == "Approve":
                self._courses.set_match(d.course_id, "APPROVED", d.bu_course, "evaluator", None, None, row.program_flags_json)
                if row.institution_id is not None and row.code is not None:
                    sha = self._syllabus_hash(the_case.case_id, d.course_id)
                    added = self._equivalencies.add_approved(row.institution_id, CourseCode.normalise(row.code), row.code, row.title, row.credits_raw, d.bu_course,
                                                             d.credits, packet.evaluator_email, sha,
                                                             f"approved by {packet.evaluator_name or packet.evaluator_email} for case {the_case.case_id}")
                    if added:
                        notes.append(f"{row.code} is now a standing BU decision: the same course from the same school will be accepted as {d.bu_course} without asking again.")
            elif d.action == "Elective":
                self._courses.set_status(d.course_id, "ELECTIVE")
            elif d.action == "Deny":
                self._courses.set_status(d.course_id, "DENIED")
            else:
                self._courses.set_status(d.course_id, "INFO_REQUESTED")
                if student is not None and student.email is not None:
                    self._ask_student(the_case, student, row, d.text or "")

        confirmed = self._decisions.get(packet.packet_id, "confirmed")
        if all(any(c.item_no == i.item_no for c in confirmed) for i in item_rows):
            self._decisions.mark_packet_decided(packet.packet_id)

        all_rows = self._courses.get_for_matching(packet.case_id)
        pending = sum(1 for r in all_rows if r.status in ("AWAITING_SYLLABUS", "SYLLABUS_RECEIVED", "MAYBE", "MATCH_PROPOSED", "WITH_EVALUATOR"))
        asked = sum(1 for r in all_rows if r.status == "INFO_REQUESTED")
        if pending == 0 and asked == 0:
            status, folder = "READY_TO_POST", "ready_to_post"
        elif pending == 0:
            status, folder = "AWAITING_STUDENT", "decision_received"
        else:
            status, folder = "DECISION_RECEIVED", "decision_received"
        self._cases.set_status(packet.case_id, status)
        # the student hears about it (an INFO question goes to them on its own, so it does not also get a status update)
        status_note = ""
        if self._status_notifier is not None and any(d.action != "Info" for d in applied):
            status_note = f"; {self._status_notifier.send(packet.case_id, 'decision', False).summary}"
        if status == "READY_TO_POST":
            notes.append("Every course of this student is now decided. Credit Evaluation staff will post the credit.")

        sent = self._send(m, packet, the_case, _describe(proposed, infos), [], _waiting(infos, [], confirmed), True, False, notes)
        return CaptureResult(packet.case_id, f"{len(applied)} decision(s) confirmed and applied; case {status}; {sent}{status_note}", folder)

    def _syllabus_hash(self, case_id: str, course_id: int) -> str | None:
        received = next((r for r in self._requests.get_received(case_id) if r.course_id == course_id), None)
        if received is None or received.doc_id is None:
            return None
        doc = next((d for d in self._documents.get_stored(case_id) if d.doc_id == received.doc_id), None)
        return None if doc is None else doc.sha256

    def _ask_student(self, the_case: CaseRecord, student: SenderIdentity, row: CourseMatchRow, question: str) -> None:
        t = self._templates.get("student_question")
        rendered = template_renderer.render(t.subject_template, t.text_template, t.html_template, {
            "subject": the_case.thread_subject, "first_name": _first_name(student.name),
            "course": f"{row.code or ''} {row.title or ''}".strip(), "question": question, "case_id": the_case.case_id,
        })
        refs: list[str] = []
        if the_case.student_message_id is not None and the_case.student_message_id.strip() != "":
            refs.append(the_case.student_message_id)
        if the_case.receipt_message_id is not None and the_case.receipt_message_id.strip() != "":
            refs.append(the_case.receipt_message_id)
        self._sender.send(OutboundMessage(student.email, rendered.subject, rendered.text, rendered.html,
                                          in_reply_to=the_case.receipt_message_id or the_case.student_message_id, references=refs),
                          "student_question", the_case.case_id)

    def _send(self, m: InboundMessage, packet: PacketRecord, the_case: CaseRecord, decision_lines: Sequence[Mapping[str, Any]], errors: Sequence[str],
              waiting: Sequence[str], final: bool, from_text: bool, notes: Sequence[str]) -> str:
        t = self._templates.get("decision_confirm")
        rendered = template_renderer.render(t.subject_template, t.text_template, t.html_template, {
            "subject": _reply_subject(m.subject), "evaluator_name": packet.evaluator_name or "colleague", "case_id": the_case.case_id,
            "decisions": list(decision_lines), "errors": list(errors), "waiting": list(waiting), "final": final, "from_text": from_text, "notes": list(notes),
            "mailto_confirm": "" if self._mail_options is None or final else mailto_link.build(self._mail_options.user, _reply_subject(m.subject), "CONFIRM"),
        })
        outcome = self._sender.send(OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id,
                                                    references=[*m.references, m.message_id]),
                                    "decision_recorded" if final else "decision_confirm", the_case.case_id)
        if outcome.sent:
            return "recorded note sent" if final else "read-back sent"
        return f"email NOT sent ({outcome.blocked_reason})"


def _describe(items: Sequence[DecisionRecord], infos: Sequence[PacketItemInfo]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for d in sorted(items, key=lambda d: d.item_no):
        item = next((i for i in infos if i.item_no == d.item_no), None)
        if d.action == "Approve":
            text = f"APPROVE {d.bu_course or ''}" + (f" ({format_credits(d.credits)} BU credits)" if d.credits is not None else "")
        elif d.action == "Elective":
            text = f"ELECTIVE credit, {format_credits(d.credits) if d.credits is not None else ''} credits, no BU equivalent"
        elif d.action == "Deny":
            text = "NO CREDIT" + ("" if d.text is None or d.text.strip() == "" else f" (reason: {d.text})")
        else:
            text = f'QUESTION for the student: "{d.text or ""}"'
        tone = {"Approve": "green", "Elective": "amber", "Deny": "red"}.get(d.action, "slate")
        course = f"{(item.code if item is not None else '') or ''} {(item.title if item is not None else '') or ''}".strip()
        out.append({"label": f"C{d.item_no}", "course": course, "text": text, "tone": tone})
    return out


def _waiting(infos: Sequence[PacketItemInfo], proposed: Sequence[DecisionRecord], confirmed: Sequence[DecisionRecord]) -> list[str]:
    return [f"C{i.item_no}: {i.code} {i.title or ''}".strip() for i in infos
            if not any(p.item_no == i.item_no for p in proposed) and not any(c.item_no == i.item_no for c in confirmed)]


def _trim(s: str) -> str:
    return s[:120] + "..." if len(s) > 120 else s


def _reply_subject(subject: str) -> str:
    parts = [p for p in subject.replace("\r", "\n").split("\n") if p != ""]
    s = " ".join(parts).strip()
    while s[:3].lower() == "re:":
        s = s[3:].lstrip()
    return "Re: " + (s[:250] if len(s) > 250 else s)

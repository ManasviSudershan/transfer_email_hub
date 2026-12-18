"""Port of PacketStage.cs.

Tasks 6.1, 6.2 and 6.7: when every recommendation for a case is ready, each department that has courses to decide gets ONE email per evaluator:
every course with the recommendation and its confidence, the closest BU courses, the checks that changed it, quoted evidence from the student's syllabus
next to the official BU syllabus (with where each came from), the syllabus files attached, and a ready-made way to answer. The subject carries a signed
[DEC-...] token so that only a reply to this exact packet, from this evaluator, can be accepted. The courses become WITH_EVALUATOR.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Protocol, runtime_checkable

from transfer_agent.domain.decisions import decision_token, mailto_link
from transfer_agent.domain.rules.credit_conversion import format_credits, format_fixed2
from transfer_agent.domain.rules.program_rules import BuCourse
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusRepository
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.course_repository import CourseMatchRow, CourseRepository, CourseRow
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository, SenderIdentity
from transfer_agent.data.repositories.info_answer_repository import InfoAnswerRepository
from transfer_agent.data.repositories.match_repository import CourseMatchRecord, MatchRepository
from transfer_agent.data.repositories.packet_repository import EvaluatorRow, PacketRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import MailAttachment, OutboundMessage
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
from transfer_agent.infrastructure.local_file_store import IFileStore
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions
from transfer_agent.application._util import to_title_case

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PacketRunResult:
    packets: int
    courses: int
    summary: str


@runtime_checkable
class IPacketDispatcher(Protocol):
    """What the message processor calls once recommendations are ready; the tests that do not exercise evaluators plug in a do-nothing version."""

    def run_for_case(self, case_id: str) -> PacketRunResult: ...


class NoPackets:
    def run_for_case(self, case_id: str) -> PacketRunResult:
        return PacketRunResult(0, 0, "evaluator packets are switched off in this run")


@dataclass(frozen=True, slots=True)
class _Item:
    row: CourseMatchRow
    course: CourseRow
    match: CourseMatchRecord
    decision: dict[str, Any]
    department: str


@dataclass(frozen=True, slots=True)
class _AssessedCourse:
    code: str
    coverage: Decimal
    level: str
    overlaps: list[tuple[str, str]]


@dataclass(frozen=True, slots=True)
class _Collected:
    the_case: CaseRecord
    student: SenderIdentity | None
    items: list[_Item]
    titles: dict[str, str]
    catalog_rows: dict[str, BuCourse]


def _title_case(s: str) -> str:
    return to_title_case(s.lower())


def _assessments(decision: dict[str, Any]) -> list[_AssessedCourse]:
    arr = decision.get("assessments")
    if arr is None:
        return []
    return [_AssessedCourse(a["bu_course"] or "", Decimal(str(a["coverage"])), a["level_check"] or "unclear",
                            [(o["student_quote"] or "", o["bu_quote"] or "") for o in a["verified_overlap"]]) for a in arr]


def _best_assessed(decision: dict[str, Any]) -> str | None:
    with_overlap = [a for a in _assessments(decision) if len(a.overlaps) > 0]
    if not with_overlap:
        return None
    return sorted(with_overlap, key=lambda a: -a.coverage)[0].code


def _combined(m: CourseMatchRecord) -> list[str]:
    return [] if m.combined_with is None else (json.loads(m.combined_with) or [])


def _round_pct(coverage: Decimal) -> int:
    """Math.Round(coverage * 100) (decimal, banker's rounding)."""
    return int((coverage * 100).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _credits_or_blank(value: Decimal | None) -> str:
    return "" if value is None else format_credits(value)


class PacketStage:
    def __init__(self, courses: CourseRepository, matches: MatchRepository, requests: SyllabusRequestRepository, documents: DocumentRepository,
                 files: IFileStore, bu: BuSyllabusRepository, catalog: CatalogRepository, info_answers: InfoAnswerRepository,
                 packets: PacketRepository, identities: IdentityRepository, cases: CaseRepository, institutions: EquivalencyRepository,
                 templates: EmailTemplateRepository, sender: GuardedMailSender, mail: MailOptions, decision: DecisionOptions) -> None:
        self._courses = courses
        self._matches = matches
        self._requests = requests
        self._documents = documents
        self._files = files
        self._bu = bu
        self._catalog = catalog
        self._info_answers = info_answers
        self._packets = packets
        self._identities = identities
        self._cases = cases
        self._institutions = institutions
        self._templates = templates
        self._sender = sender
        self._mail = mail
        self._decision = decision

    def run_pending(self, only_cases: Collection[str] | None = None) -> str:
        done: list[str] = []
        for case_id in self._packets.get_cases_ready_for_packet():
            if only_cases is not None and case_id not in only_cases:
                continue
            done.append(f"{case_id}: {self.run_for_case(case_id).summary}")
        return "nothing waiting to be sent to an evaluator" if not done else "; ".join(done)

    def run_for_case(self, case_id: str) -> PacketRunResult:
        collected = self._collect(case_id, lambda st: st == "MATCH_PROPOSED")
        if collected is None:
            return PacketRunResult(0, 0, "no course is waiting for an evaluator")
        key = self._decision.key()

        sent_packets = 0
        covered: set[int] = set()
        notes: list[str] = []
        groups: dict[str, list[_Item]] = {}
        for i in collected.items:
            groups.setdefault(i.department, []).append(i)
        for dept, group in groups.items():
            evaluators = [] if dept.strip() == "" else self._packets.get_active_evaluators(dept)
            if len(evaluators) == 0:
                notes.append(f'no active evaluator for "{dept}" ({", ".join(str(g.row.code) if g.row.code is not None else "" for g in group)})')
                log.warning('Case %s: no active evaluator for department "%s"; its courses wait.', case_id, dept)
                continue
            ordered = sorted(group, key=lambda i: (i.row.doc_id, i.row.row_no))
            for evaluator in evaluators:
                packet = self._packets.create(case_id, dept, evaluator.email, evaluator.name, [(n + 1, it.row.course_id) for n, it in enumerate(ordered)])
                token = decision_token.create(key, case_id, packet.packet_id, packet.version, evaluator.email)
                built = self._build(collected.the_case, collected.student, evaluator, dept, token, ordered, collected.titles, collected.catalog_rows)
                outcome = self._sender.send(built, "evaluator_packet", case_id)
                if not outcome.sent:
                    self._packets.delete_unsent(packet.packet_id)  # withdrawn: the next run offers these courses again
                    notes.append(f"packet to {evaluator.email} NOT sent ({outcome.blocked_reason})")
                    continue
                self._packets.set_message_id(packet.packet_id, outcome.message_id)
                sent_packets += 1
                for it in ordered:
                    covered.add(it.row.course_id)

        for course_id in covered:
            self._courses.set_status(course_id, "WITH_EVALUATOR")
        if len(covered) > 0:
            self._cases.set_status(case_id, "WITH_EVALUATOR")
        return PacketRunResult(sent_packets, len(covered),
                               f"{sent_packets} packet(s) sent covering {len(covered)} course(s)" + ("; " + "; ".join(notes) if len(notes) > 0 else ""))

    def _collect(self, case_id: str, status_filter: Callable[[str], bool]) -> _Collected | None:
        """The courses of a case that have a recommendation in the given states, with the department that decides each one."""
        the_case = self._cases.find(case_id)
        rows = [r for r in self._courses.get_for_matching(case_id) if status_filter(r.status)]
        if the_case is None or len(rows) == 0:
            return None
        student = None if the_case.bu_id is None else self._identities.find_by_bu_id(the_case.bu_id)

        course_rows = {(c.doc_id, c.row_no): c for c in self._courses.get_by_case(case_id)}
        records = {r.course_id: r for r in self._matches.get_by_case(case_id)}
        catalog_rows = {c.code: c for c in self._catalog.get_bu_catalog()}
        titles = self._catalog.get_bu_titles()

        # which department decides each course: that of the BU course recommended, or the closest one, or else the student's program
        items: list[_Item] = []
        for r in rows:
            rec = records.get(r.course_id)
            course = course_rows.get((r.doc_id, r.row_no))
            if rec is None or course is None:
                continue
            doc = json.loads(rec.decision_json, parse_float=Decimal)
            bu_code = rec.bu_course or rec.closest_course or _best_assessed(doc)
            cr = catalog_rows.get(bu_code) if bu_code is not None else None
            dept = cr.program if cr is not None else None
            items.append(_Item(r, course, rec, doc, dept if dept is not None else (student.program if student is not None and student.program is not None else "")))
        return None if len(items) == 0 else _Collected(the_case, student, items, titles, catalog_rows)

    def preview(self, case_id: str) -> list[OutboundMessage]:
        """The packet exactly as the first evaluator of each department would get it, built from the case as it is now, WITHOUT saving or sending anything
        (a preview for --preview-packet). It covers courses that are with an evaluator already, and its decision tag is a placeholder that no reply would be accepted with."""
        collected = self._collect(case_id, lambda st: st in ("MATCH_PROPOSED", "WITH_EVALUATOR"))
        if collected is None:
            return []
        result: list[OutboundMessage] = []
        groups: dict[str, list[_Item]] = {}
        for i in collected.items:
            groups.setdefault(i.department, []).append(i)
        for dept, group in groups.items():
            found = [] if dept.strip() == "" else self._packets.get_active_evaluators(dept)
            evaluator = found[0] if found else EvaluatorRow(dept, "Dr. Faculty Evaluator", "evaluator@example.invalid")
            ordered = sorted(group, key=lambda i: (i.row.doc_id, i.row.row_no))
            result.append(self._build(collected.the_case, collected.student, evaluator, dept, "DEC-preview.0.0000000000000000", ordered,
                                      collected.titles, collected.catalog_rows))
        return result

    def _build(self, the_case: CaseRecord, student: SenderIdentity | None, evaluator: EvaluatorRow, department: str, token: str, items: list[_Item],
               titles: dict[str, str], catalog_rows: dict[str, BuCourse]) -> OutboundMessage:
        school_ids = list(dict.fromkeys(i.course.institution_id for i in items if i.course.institution_id is not None))
        schools = self._institutions.get_institutions(school_ids)
        received = {r.course_id: r for r in self._requests.get_received(the_case.case_id)}
        stored = {d.doc_id: d for d in self._documents.get_stored(the_case.case_id)}

        # the BU syllabi compared: shown by origin, attached as files
        compared = list(dict.fromkeys(a.code for i in items for a in _assessments(i.decision)[:3]))
        bu_files = {f.course_code: f for f in self._bu.get_current_files(compared)}

        def origin(code: str) -> str:
            f = bu_files.get(code)
            return f"official BU syllabus ({f.term}, v{f.version})" if f is not None else "bulletin description only (derived)"

        attachments: list[MailAttachment] = []
        seen: set[str] = set()
        student_answers: dict[int, Any] = {}
        for a in self._info_answers.get_by_case(the_case.case_id):
            student_answers[a.course_id] = a  # the last answer per course
        for f in self._documents.get_info_answer_files(the_case.case_id):
            if ("A" + str(f.doc_id)) not in seen:
                seen.add("A" + str(f.doc_id))
                attachments.append(MailAttachment(f.file_name, "application/octet-stream", self._files.read(f.path)))
        data: list[dict[str, Any]] = []
        # the subject is rendered by the template; the reply links need it, so it is built the same way first
        template = self._templates.get("evaluator_packet")
        subject = template_renderer.render(template.subject_template, "", None, {
            "case_id": the_case.case_id, "token": token, "student_name": student.name if student is not None and student.name is not None else "a student",
            "department": department, "items": [None for _ in items],
        }).subject

        user = self._mail.user

        def reply_link(line: str) -> str:
            return mailto_link.build(user, subject, line + "\r\n")

        n = 0
        for it in items:
            n += 1
            label = f"C{n}"
            c = it.course
            assessments = _assessments(it.decision)
            bu_code = it.match.bu_course or it.match.closest_course
            focus = next((a for a in assessments if bu_code is not None and a.code == bu_code), None)
            if focus is None:
                focus = next((a for a in assessments if len(a.overlaps) > 0), None)
            shown = sorted(assessments, key=lambda a: (not (len(a.overlaps) > 0), -a.coverage))[:3]

            # the student's syllabus: a file (attached) or a link
            rcv = received.get(it.row.course_id)
            if rcv is not None and rcv.doc_id is not None and rcv.doc_id in stored:
                file = stored[rcv.doc_id]
                syllabus = f"attached as {file.file_name}"
                if ("S" + str(file.doc_id)) not in seen:
                    seen.add("S" + str(file.doc_id))
                    attachments.append(MailAttachment(file.file_name, "application/pdf", self._files.read(file.path)))
            else:
                syllabus = f"a link from the student: {rcv.source_url}" if rcv is not None and rcv.source_url is not None else "not available"

            for a in shown:
                f = bu_files.get(a.code)
                if f is not None and ("B" + a.code) not in seen:
                    seen.add("B" + a.code)
                    attachments.append(MailAttachment(f.file_name, "application/pdf", f.pdf))

            kind = it.match.kind
            combined = _combined(it.match)
            closest = it.match.closest_course
            if kind == "Equivalent":
                recommendation = f"EQUIVALENT to {it.match.bu_course or ''}"
            elif kind == "Combined":
                recommendation = f"COMBINED courses: {' + '.join(combined)}"
            elif kind == "Elective":
                recommendation = "ELECTIVE (no close BU course)" if closest is None else f"ELECTIVE (closest BU course: {closest})"
            elif kind == "NoCredit":
                recommendation = "NO CREDIT"
            else:
                recommendation = "NEEDS YOUR READING (the matcher could not compare the syllabus)"
            elective_credits = format_credits(c.credits_bu if c.credits_bu is not None else Decimal(0))
            if kind == "Equivalent":
                reply = f"{label}: APPROVE {it.match.bu_course or ''}"
            elif kind == "Combined":
                reply = f"{label}: APPROVE {combined[0] if combined else ''}"
            elif kind == "NoCredit":
                reply = f"{label}: DENY  reason: "
            elif kind == "Elective":
                reply = f"{label}: ELECTIVE {elective_credits}"
            else:
                reply = f"{label}: INFO "
            # for the HTML email: a coloured badge, a plain headline, and one-click replies (each opens a reply with the answer already typed in)
            if kind == "Equivalent":
                badge, tone = "Equivalent", "green"
            elif kind == "Combined":
                badge, tone = "Combined courses", "green"
            elif kind == "Elective":
                badge, tone = "Elective credit", "amber"
            elif kind == "NoCredit":
                badge, tone = "No credit", "red"
            else:
                badge, tone = "Needs your reading", "slate"
            if kind == "Equivalent":
                headline = f"{it.match.bu_course or ''} \u00b7 {titles.get(it.match.bu_course or '', '')}".rstrip(" \u00b7")
            elif kind == "Combined":
                headline = " + ".join(combined)
            elif kind == "Elective":
                headline = "No close BU course" if closest is None else \
                    f"No exact equivalent. Closest BU course: {closest} \u00b7 {titles.get(closest, '')}".rstrip(" \u00b7")
            elif kind == "NoCredit":
                headline = "The course does not qualify for transfer credit"
            else:
                headline = "The AI could not compare this syllabus, so it needs your reading"
            if kind == "Equivalent":
                approve_course = it.match.bu_course
            elif kind == "Combined":
                approve_course = combined[0] if combined else None
            else:
                approve_course = closest
            if kind in ("Equivalent", "Combined"):
                primary = "approve"
            elif kind == "Elective":
                primary = "elective"
            elif kind == "NoCredit":
                primary = "deny"
            else:
                primary = "info"
            warnings: list[str] = []
            adj = it.decision.get("adjustments")
            if adj is not None:
                warnings.extend(x for x in ((y or "") for y in adj) if len(x) > 0)
            answer = student_answers.get(it.row.course_id)
            if answer is not None:
                warnings.append("The student answered your question with the attached file(s)." if answer.text is None or answer.text.strip() == ""
                                else f'The student answered your question: "{answer.text}"')
            if it.row.match_source == "official-blocked":
                warnings.append("An earlier BU decision for this course was blocked by a program rule; please decide it again.")

            calendar = "" if c.calendar is None or c.calendar.strip() == "" else c.calendar + " "
            school = schools.get(c.institution_id) if c.institution_id is not None else None
            candidates = []
            for i, a in enumerate(shown):
                cr = catalog_rows.get(a.code)
                if cr is not None:
                    credits = None if cr.credits is None else format_credits(cr.credits)
                else:
                    credits = "?"
                candidates.append({
                    "rank": i + 1, "code": a.code, "title": titles.get(a.code, ""), "credits": credits,
                    "coverage": f"{_round_pct(a.coverage)}%", "coverage_pct": _round_pct(a.coverage), "overlaps": len(a.overlaps),
                    "level": a.level.replace("_", " "), "origin": origin(a.code),
                })
            data.append({
                "label": label, "code": c.code, "title": c.title, "term": c.term, "grade": c.grade,
                "school": _title_case(school.name if school is not None else "the student's school"),
                "credits_line": f"{_credits_or_blank(c.credits_raw)} {calendar}credits = {format_fixed2(c.credits_bu) if c.credits_bu is not None else '?'} BU credits",
                "recommendation": recommendation, "confidence": it.match.confidence, "summary": it.match.summary or "",
                "warnings": warnings,
                "candidates": candidates,
                "evidence_course": focus.code if focus is not None else "",
                "evidence": [{"student": o[0], "bu": o[1]} for o in (focus.overlaps if focus is not None else [])[:3]],
                "syllabus": syllabus, "reply_line": reply.rstrip(),
                "mailto_primary": mailto_link.build(user, subject, reply + "\r\n"),
                "badge": badge, "tone": tone, "headline": headline, "primary": primary,
                "can_approve": approve_course is not None and approve_course.strip() != "", "approve_course": approve_course or "",
                "mailto_approve": "" if approve_course is None else reply_link(f"{label}: APPROVE {approve_course}"),
                "mailto_elective": reply_link(f"{label}: ELECTIVE {elective_credits}"), "elective_credits": elective_credits,
                "mailto_deny": reply_link(f"{label}: DENY  reason: "), "mailto_info": reply_link(f"{label}: INFO  "),
            })

        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "case_id": the_case.case_id, "token": token, "student_name": student.name if student is not None and student.name is not None else "a student",
            "bu_id": the_case.bu_id, "program": student.program if student is not None and student.program is not None else "",
            "department": department, "evaluator_name": evaluator.name, "items": data,
        })
        return OutboundMessage(evaluator.email, rendered.subject, rendered.text, rendered.html, attachments=attachments)

"""Port of Services/MessageProcessor.cs: one message, start to finish: route it, claim it, do what the rule says, file it, record it (plan section 6.1)."""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.files import file_hash
from transfer_agent.domain.routing import attachment_policy, subject_tags
from transfer_agent.domain.routing import router as router_module
from transfer_agent.domain.routing.attachment_policy import AttachmentStatus
from transfer_agent.domain.routing.router import RouteAction, RouteDecision, SenderRole
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.connection import InvalidOperationError
from transfer_agent.data.repositories.document_repository import DocumentRecord, DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository, SenderIdentity
from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.imail_gateway import IMailGateway
from transfer_agent.mail.mail_models import InboundMessage, OutboundMessage
from transfer_agent.application.document_reviewer import DocumentReviewer, ReviewDocument, ReviewStudent
from transfer_agent.application.facts_builder import FactsBuilder
from transfer_agent.application.matching_stage import MatchingStage
from transfer_agent.application.syllabus_intake import SyllabusIntake, SyllabusReply

if TYPE_CHECKING:
    from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
    from transfer_agent.infrastructure.local_file_store import IFileStore
    from transfer_agent.application.decision_capture import DecisionCapture
    from transfer_agent.application.info_answer_stage import InfoAnswerStage
    from transfer_agent.application.packet_stage import IPacketDispatcher
    from transfer_agent.application.posting_stage import PostingStage
    from transfer_agent.application.status_stage import IStatusNotifier

log = logging.getLogger(__name__)

CASES_ROOT = "BU-Transfer/Cases"

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


class ProcessStatus(Enum):
    Processed = 0
    AlreadyProcessed = 1
    NotBuiltYet = 2


@dataclass(frozen=True, slots=True)
class ProcessResult:
    status: ProcessStatus
    decision: RouteDecision
    case_id: str | None
    detail: str


# Actions whose agents do not exist yet. Such messages are left in the INBOX untouched, and not marked processed,
# so the agent built for them later still finds them.
NOT_BUILT = frozenset({RouteAction.NewInstitution})


def _first_name(full_name: str | None) -> str | None:
    parts = [p for p in (full_name or "").split(" ") if p]
    return parts[0] if parts else None


def _reply_references(m: InboundMessage) -> list[str]:
    return [*m.references, m.message_id]


# "Re: " once, however many times the subject already carries it, on a single line.
def _reply_subject(subject: str) -> str:
    parts = [p for p in subject.replace("\r", "\n").split("\n") if p]
    s = " ".join(parts).strip()
    while s[:3].lower() == "re:":
        s = s[3:].lstrip()
    return "Re: " + (s[:200] if len(s) > 200 else s)


def _format_size(n: int) -> str:
    if n < 1024:
        return f"{n} bytes"
    if n < 1024 * 1024:
        return f"{Decimal(n / 1024.0).quantize(Decimal(1), rounding=ROUND_HALF_UP)} KB"
    return f"{Decimal(n / (1024.0 * 1024)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)} MB"


def _folder_key_for(status: str | None) -> str:
    """Where the email of a case belongs on the folder board, from the case status."""
    if status == "NEEDS_INFO":
        return "needs_info"
    if status in ("AWAITING_SYLLABUS", "AWAITING_STUDENT"):
        return "awaiting_syllabus"
    if status in ("MATCHING", "READY_FOR_EVALUATOR"):
        return "matching"
    if status == "WITH_EVALUATOR":
        return "with_evaluator"
    if status == "DECISION_RECEIVED":
        return "decision_received"
    if status in ("READY_TO_POST", "POSTING_SENT"):
        return "ready_to_post"
    if status == "CLOSED":
        return "closed"
    if status == "HUMAN_REVIEW":
        return "human_review"
    return "intake"


class MessageProcessor:
    CasesRoot = CASES_ROOT
    NotBuilt = NOT_BUILT

    def __init__(self, mail: IMailGateway, facts: FactsBuilder, processed: ProcessedMessageRepository, folders: StatusFolderRepository,
                 cases: CaseRepository, identities: IdentityRepository, templates: EmailTemplateRepository, documents: DocumentRepository,
                 files: "IFileStore", sender: "GuardedMailSender", reviewer: DocumentReviewer, syllabus_intake: SyllabusIntake,
                 matching: MatchingStage, evaluator_packets: "IPacketDispatcher", decision_capture: "DecisionCapture",
                 info_answers: "InfoAnswerStage", status_notifier: "IStatusNotifier", posting: "PostingStage", clock: Clock) -> None:
        self._mail = mail
        self._facts = facts
        self._processed = processed
        self._folders = folders
        self._cases = cases
        self._identities = identities
        self._templates = templates
        self._documents = documents
        self._files = files
        self._sender = sender
        self._reviewer = reviewer
        self._syllabus_intake = syllabus_intake
        self._matching = matching
        self._evaluator_packets = evaluator_packets
        self._decision_capture = decision_capture
        self._info_answers = info_answers
        self._status_notifier = status_notifier
        self._posting = posting
        self._clock = clock

    def process(self, m: InboundMessage) -> ProcessResult:
        f = self._facts.build(m)
        decision = router_module.route_inbound(f)
        # A question about a case is the status agent's (phase 7), except when an evaluator is waiting for the student's answer: then it IS that answer.
        answers_info = False
        if decision.action == RouteAction.AnswerStatus:
            tagged = subject_tags.find_case_id(m.subject)
            answers_info = tagged is not None and self._info_answers.waiting(tagged)
        if decision.action in NOT_BUILT and not answers_info:
            return ProcessResult(ProcessStatus.NotBuiltYet, decision, None, f"{decision.rule} {decision.action.name}: agent not built yet")

        if not self._processed.try_claim(m.message_id, m.from_address, m.subject):
            return ProcessResult(ProcessStatus.AlreadyProcessed, decision, None, "already claimed or processed")

        case_id: str | None = None
        folder_key: str | None = None   # set when the document review decides where the email belongs
        action = decision.action
        if action == RouteAction.IntakeAndParse:
            case_id, outcome, folder_key = self._open_case(m)
        elif action == RouteAction.AnswerStatus:
            if answers_info:
                case_id, outcome, folder_key = self._receive_info_answer(m, [])
            else:
                # a question about the student's own case (phase 7): the answer is the status update, built from the stored states
                case_id = subject_tags.find_case_id(m.subject)
                reply = self._status_notifier.send(case_id, "question", True)
                outcome = f"question answered with the status update; {reply.summary}"
                found = self._cases.find(case_id)
                folder_key = _folder_key_for(found.status if found is not None else None)
        elif action == RouteAction.ClosePosted:
            try:
                closed = self._posting.close_posted(m.text_body, m.subject)
                outcome = closed.summary
                folder_key = closed.folder_key
            except Exception as ex:
                log.warning("Closing the posted cases failed.", exc_info=ex)
                outcome = f"POSTED reply could not be processed ({type(ex).__name__}); sent to human review"
                folder_key = "human_review"
        elif action == RouteAction.CaptureDecision:
            try:
                captured = self._decision_capture.handle(m)
                case_id, outcome, folder_key = captured.case_id, captured.outcome, captured.folder_key
            except Exception as ex:
                # never lose an evaluator's reply: a person looks at it
                log.warning("Reading the evaluator reply %s failed.", m.subject, exc_info=ex)
                outcome = f"evaluator reply could not be processed ({type(ex).__name__}); sent to human review"
                folder_key = "human_review"
        elif action == RouteAction.MatchSyllabus:
            case_id, outcome, folder_key = self._receive_syllabus(m)
        elif action == RouteAction.ReplyNeedsInfo:
            outcome = self._reply_needs_info(m)
        elif action == RouteAction.ReplyUnknownSender:
            outcome = self._reply_unknown_sender(m)
        elif action == RouteAction.AlertStaff:
            log.warning("Quarantined (%s): %s from %s; staff are alerted by the alert sweep", decision.rule, decision.reason, m.from_address)
            self._record_rejected(m, decision.reason)   # hashes and reasons only: a quarantined file is never written to disk
            outcome = "quarantined; staff alert logged"
            # Only an authenticated, known student gets an explanation; anyone else would be a reply to a possible forger.
            if decision.rule == "R2" and f.has_unsafe_attachment and f.auth_passed and f.sender == SenderRole.Student:
                outcome += "; " + self._reply_unsafe_file(m)
        else:
            outcome = "sent to human review" if action == RouteAction.HumanReview else "ignored"

        folder = self._folder_path(folder_key if folder_key is not None else decision.status_key)
        if case_id is not None:
            label = f"{CASES_ROOT}/{case_id}"
            self._mail.ensure_folders([label])
            self._mail.copy(m.folder, m.uid, label)   # the per-case label, so one click shows every email of the case
        self._mail.move(m.folder, m.uid, folder)
        self._processed.complete(m.message_id, folder, outcome, case_id)

        log.info('%s -> %s: %s (from %s, "%s")', decision.rule, folder, outcome, m.from_address, m.subject)
        return ProcessResult(ProcessStatus.Processed, decision, case_id, outcome)

    # R5: create the case, then send the receipt (T1). The case is saved first so a reply that crosses with the receipt already finds it.
    def _open_case(self, m: InboundMessage) -> tuple[str, str, str | None]:
        student = self._identities.find(m.from_address)
        case_id = self._cases.reserve_case_id(self._clock.now().year)

        receipt = self._templates.get("receipt")
        # The case row comes first: the documents rows refer to it, and a reply that crosses with the receipt must find it.
        thread = template_renderer.render(receipt.subject_template, "", None, {"case_id": case_id})
        self._cases.insert(CaseRecord(case_id, student.bu_id, "INTAKE", thread.subject, m.message_id, " ".join(m.references), None))

        accepted, skipped, review_docs = self._ingest_attachments(m, case_id)
        d = m.date
        rendered = template_renderer.render(receipt.subject_template, receipt.text_template, receipt.html_template, {
            "first_name": _first_name(student.name) or "there",
            "case_id": case_id,
            "received_date": f"{_MONTHS[d.month - 1]} {d.day}, {d.year}",
            "files": accepted,
            "skipped_files": skipped,
        })

        sent = self._sender.send(
            OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id, references=_reply_references(m)),
            "receipt", case_id)
        if sent.sent:
            self._cases.set_receipt_message_id(case_id, sent.message_id)
        else:
            log.warning("Case %s opened but the receipt was not sent: %s", case_id, sent.blocked_reason)

        stored = len(accepted)
        if sent.sent:
            summary = f"case {case_id} opened; {stored} file(s) stored, {len(skipped)} skipped; receipt sent"
        else:
            summary = f"case {case_id} opened; {stored} file(s) stored, {len(skipped)} skipped; receipt NOT sent ({sent.blocked_reason})"

        # Task 3.8: is each document a transcript, and is it this student's? A failure of ours here (model down) defers the check
        # instead of holding the case: the email stays in 01-Intake and the case in INTAKE.
        try:
            record = self._cases.find(case_id)
            review = self._reviewer.review(record, ReviewStudent(student.name or "", student.email or m.from_address, student.start_term, student.program),
                                           review_docs)
            return case_id, f"{summary}; review: {review.summary}", review.folder_key
        except Exception as ex:
            log.warning("Document review of %s failed; the case stays in intake.", case_id, exc_info=ex)
            return case_id, f"{summary}; review deferred ({type(ex).__name__})", None

    def _receive_info_answer(self, m: InboundMessage, docs: Sequence[ReviewDocument]) -> tuple[str, str, str | None]:
        case_id = subject_tags.find_case_id(m.subject)
        record = self._cases.find(case_id)
        student = self._identities.find(m.from_address)
        try:
            r = self._info_answers.receive(record, _first_name(student.name), m, docs)
            return case_id, r.summary, r.folder_key
        except Exception as ex:
            log.warning("Passing the student's answer on %s to the evaluator failed.", case_id, exc_info=ex)
            return case_id, f"answer could not be passed on ({type(ex).__name__}); sent to human review", "human_review"

    # R4 (task 4.3): the student answered a syllabus request. The router has already checked that the case is theirs.
    def _receive_syllabus(self, m: InboundMessage) -> tuple[str, str, str | None]:
        case_id = subject_tags.find_case_id(m.subject)
        record = self._cases.find(case_id)
        student = self._identities.find(m.from_address)
        accepted, skipped, docs = self._ingest_attachments(m, case_id)
        try:
            result = self._syllabus_intake.receive(record, _first_name(student.name),
                                                   SyllabusReply(m.message_id, m.references, m.from_address, m.text_body), docs, skipped)
            if result.nothing_waiting and self._info_answers.waiting(case_id):
                # an evaluator asked this student a question: the files and text are the answer, not a new transcript
                a_case_id, a_outcome, a_folder = self._receive_info_answer(m, docs)
                return a_case_id, f"{len(accepted)} file(s) stored, {len(skipped)} skipped; {a_outcome}", a_folder
            if result.nothing_waiting:
                # No syllabus was asked for: a corrected or extra transcript. Judge it like a first submission; a verified one replaces the problem documents.
                if not docs:
                    return (case_id, f"{len(accepted)} file(s) stored, {len(skipped)} skipped; nothing new to review; "
                            + self._tell_about_unusable_files(record, student, m, skipped), "human_review")
                review = self._reviewer.review(record, ReviewStudent(student.name or "", student.email or m.from_address, student.start_term, student.program),
                                               docs, replacement=True)
                return case_id, f"{len(accepted)} file(s) stored, {len(skipped)} skipped; reviewed as new documents: {review.summary}", review.folder_key
            # Phase 5: a recommendation for every course whose syllabus has now arrived. A failure here never loses the reply; the sweep retries.
            matched = ""
            try:
                matched = "; matching: " + self._matching.run_for_case(case_id).summary
                # Phase 6: when every recommendation is ready, the evaluators of the departments concerned receive their packets.
                found = self._cases.find(case_id)
                if found is not None and found.status == "READY_FOR_EVALUATOR":
                    matched += "; evaluators: " + self._evaluator_packets.run_for_case(case_id).summary
            except Exception as ex:
                log.warning("Matching for %s failed; it will be retried.", case_id, exc_info=ex)
                matched = "; matching deferred"
            return case_id, f"{len(accepted)} file(s) stored, {len(skipped)} skipped; {result.summary}{matched}", result.folder_key
        except Exception as ex:
            # Our fault (database or mail): a person looks at it, and the stored files are not lost.
            log.warning("Syllabus intake for %s failed.", case_id, exc_info=ex)
            return case_id, f"{len(accepted)} file(s) stored; syllabus intake failed ({type(ex).__name__})", "human_review"

    # A reply whose files could not be used at all (a copy of a file already received, a type we cannot read): say so, instead of staying silent.
    def _tell_about_unusable_files(self, the_case: CaseRecord, student: SenderIdentity, m: InboundMessage,
                                   skipped: Sequence[Mapping[str, Any]]) -> str:
        if not skipped:
            return "no email needed"
        template = self._templates.get("document_issues")
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "subject": the_case.thread_subject,
            "first_name": _first_name(student.name) or "",
            "case_id": the_case.case_id,
            "items": [{"message": f'We could not use "{f["name"]}": {f["reason"]}. If you changed the file, please check that the new version was attached, not the old one.'}
                      for f in skipped],
            "ask_student": True,
            "needs_person": False,
        })
        sent = self._sender.send(
            OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id, references=_reply_references(m)),
            "document_issues", the_case.case_id)
        return "told the student which files could not be used" if sent.sent else f"notice NOT sent ({sent.blocked_reason})"

    # Hash every attachment, save the usable ones under the case, and record all of them (stored or rejected) in documents.
    def _ingest_attachments(self, m: InboundMessage, case_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ReviewDocument]]:
        accepted: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        to_review: list[ReviewDocument] = []
        for a in m.attachments:
            sha = file_hash.sha256_hex(a.content)
            verdict = attachment_policy.assess(a.file_name, a.content_type, len(a.content))
            reason: str | None = None if verdict.accepted else verdict.reason
            if verdict.accepted and self._documents.has_stored(case_id, sha):
                reason = "a copy of this file was already received"

            if reason is not None:
                self._documents.record(DocumentRecord(case_id, m.message_id, a.file_name, a.content_type, len(a.content), sha, "rejected", reason, None))
                skipped.append({"name": a.file_name, "reason": reason})
                continue

            path = self._files.save(case_id, sha, a.file_name, a.content)
            doc_id = self._documents.record(DocumentRecord(case_id, m.message_id, a.file_name, a.content_type, len(a.content), sha, "stored", None, path))
            to_review.append(ReviewDocument(doc_id, a.file_name, a.content, sha))
            accepted.append({"name": a.file_name, "size": _format_size(len(a.content))})
        return accepted, skipped, to_review

    # A quarantined message keeps no files, only evidence: who sent which hash, and why it was refused.
    def _record_rejected(self, m: InboundMessage, message_reason: str) -> None:
        for a in m.attachments:
            verdict = attachment_policy.assess(a.file_name, a.content_type, len(a.content))
            self._documents.record(DocumentRecord(None, m.message_id, a.file_name, a.content_type, len(a.content), file_hash.sha256_hex(a.content),
                                                  "rejected", verdict.reason if verdict.status == AttachmentStatus.Unsafe else message_reason, None))

    # T2b: tell a known student why a file was refused.
    def _reply_unsafe_file(self, m: InboundMessage) -> str:
        template = self._templates.get("unsafe_file")
        student = self._identities.find(m.from_address)
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "subject": _reply_subject(m.subject),
            "first_name": _first_name(student.name) or "",
            "files": [a.file_name for a in m.attachments if attachment_policy.is_unsafe(a.file_name, a.content_type)],
        })
        sent = self._sender.send(
            OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id, references=_reply_references(m)),
            "unsafe_file", None)
        return "told the student which file was refused" if sent.sent else f"refusal reply NOT sent ({sent.blocked_reason})"

    # R6 (T2): no attachment, or attachments we cannot read.
    def _reply_needs_info(self, m: InboundMessage) -> str:
        unreadable = len(m.attachments) > 0
        case_id = subject_tags.find_case_id(m.subject)
        existing = self._cases.find(case_id) if case_id is not None else None
        subject = _reply_subject(existing.thread_subject) if existing is not None else _reply_subject(m.subject)

        template = self._templates.get("needs_info")
        student = self._identities.find(m.from_address)
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "subject": subject,
            "first_name": _first_name(student.name) or "",
            "reason": "unreadable" if unreadable else "no_attachment",
            "files": [a.file_name for a in m.attachments],
        })
        sent = self._sender.send(
            OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id, references=_reply_references(m)),
            "needs_info", case_id)
        return "asked the sender for a readable transcript" if sent.sent else f"reply NOT sent ({sent.blocked_reason})"

    # R7 (T3): the sender is not in the roster.
    def _reply_unknown_sender(self, m: InboundMessage) -> str:
        template = self._templates.get("unknown_sender")
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template,
                                            {"subject": _reply_subject(m.subject)})
        sent = self._sender.send(
            OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id, references=_reply_references(m)),
            "unknown_sender", None)
        return "told the sender to use the registered email" if sent.sent else f"reply NOT sent ({sent.blocked_reason})"

    def _folder_path(self, status_key: str) -> str:
        for f in self._folders.get_all():
            if f.status_key == status_key:
                return f.folder_path
        raise InvalidOperationError(f"status_folders has no row for '{status_key}'.")

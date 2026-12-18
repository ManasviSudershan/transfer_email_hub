"""Port of Services/DocumentReviewer.cs (with DocumentAnalysis, IDocumentAnalyzer and LiveDocumentAnalyzer, defined in the same C# file).

Task 3.8 and 3.12. After the receipt, every stored document is read, parsed and checked: is it a transcript, is it THIS student's, can it
be read? A document that passes has its courses saved (as printed) and each one run through the rules. A document that fails is held and
the student is told exactly why; one that needs a person goes to 98-Human-Review. Nothing from a document that appears to belong to
someone else is kept.
"""
from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from transfer_agent.agents.documents import pdf_text_extractor
from transfer_agent.agents.transcript_parser import ParseUsage
from transfer_agent.domain.clock import Clock
from transfer_agent.domain.parsing import content_check
from transfer_agent.domain.parsing.content_check import ContentOutcome, ContentVerdict
from transfer_agent.domain.parsing.parse_validator import FlagSeverity, ParseReport
from transfer_agent.domain.parsing.parsed_transcript import ParsedTranscript
from transfer_agent.domain.rules import calendar_inference, rules_engine
from transfer_agent.domain.rules.rules_config import RulesConfig
from transfer_agent.domain.rules.rules_engine import CourseInput, CourseKind, Eligibility, StudentInput
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.course_repository import CourseRepository, CourseRow
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.llm_usage_repository import LlmUsageRepository, LlmUsageRow
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.application._util import split_spaces, to_json

if TYPE_CHECKING:
    from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
    from transfer_agent.application.equivalency_stage import EquivalencyStage
    from transfer_agent.application.format_memory import FormatMemory
    from transfer_agent.application.status_stage import IStatusNotifier
    from transfer_agent.application.syllabus_request_stage import SyllabusRequestStage

log = logging.getLogger(__name__)


class AnalysisKind(Enum):
    Text = 0
    Scanned = 1
    Unsupported = 2


@dataclass(frozen=True, slots=True)
class DocumentAnalysis:
    """What reading one document produced. transcript is None when the text could not be turned into anything.
    effective_calendar is what the document says, or (only for a staff-verified format) what is remembered about the school."""
    kind: AnalysisKind
    transcript: ParsedTranscript | None
    report: ParseReport | None
    effective_calendar: str | None = None
    format_id: int | None = None
    institution_id: str | None = None
    usage: ParseUsage | None = None


@runtime_checkable
class IDocumentAnalyzer(Protocol):
    """Reads a document and parses it. Behind an interface so the review logic can be tested without calling the model."""

    def analyze(self, content: bytes, file_name: str, sha256: str) -> DocumentAnalysis: ...


class LiveDocumentAnalyzer:
    """PDFs with a text layer are read and parsed (with the format memory); scans and photos wait for the vision path (3.6);
    Word files wait for their reader (3.9)."""

    def __init__(self, memory: "FormatMemory") -> None:
        self._memory = memory

    def analyze(self, content: bytes, file_name: str, sha256: str) -> DocumentAnalysis:
        extension = os.path.splitext(file_name)[1].lower()
        if extension != ".pdf":
            return DocumentAnalysis(AnalysisKind.Unsupported, None, None)

        extraction = pdf_text_extractor.extract_with_timeout(content)
        if not extraction.success:
            return DocumentAnalysis(AnalysisKind.Text, None, None)
        if extraction.looks_scanned:
            return DocumentAnalysis(AnalysisKind.Scanned, None, None)

        result = self._memory.parse(extraction.text, sha256)
        return DocumentAnalysis(AnalysisKind.Text, result.outcome.transcript, result.report, result.effective_calendar,
                                result.format.format_id if result.format else None,
                                result.format.institution_id if result.format else None,
                                result.outcome.usage)


@dataclass(frozen=True, slots=True)
class ReviewDocument:
    doc_id: int
    file_name: str
    content: bytes
    sha256: str


@dataclass(frozen=True, slots=True)
class ReviewStudent:
    name: str
    email: str
    start_term: str | None
    program: str | None = None


@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    """folder_key is the status_folders key the original email should be filed in; case_status is what the case becomes."""
    folder_key: str
    case_status: str
    summary: str
    reply_sent: bool
    deferred: bool
    courses_saved: int


def outcome_name(e: Eligibility) -> str:
    return {
        Eligibility.Eligible: "eligible",
        Eligibility.NeedsReview: "needs_review",
        Eligibility.NotEligible: "not_eligible",
        Eligibility.NoCredit: "no_credit",
    }.get(e, "pending_final_grade")


def _status_of(o: ContentOutcome) -> str:
    return {
        ContentOutcome.Pass: "verified",
        ContentOutcome.NotATranscript: "not_a_transcript",
        ContentOutcome.NoCourses: "no_courses",
        ContentOutcome.Scanned: "scanned",
        ContentOutcome.NotReadableYet: "not_readable_yet",
        ContentOutcome.SchoolUnknown: "school_unknown",
        ContentOutcome.NameMissing: "name_missing",
        ContentOutcome.NameUncertain: "name_uncertain",
        ContentOutcome.NameMismatch: "name_mismatch",
    }.get(o, "needs_looking_at")


class DocumentReviewer:
    def __init__(self, analyzer: IDocumentAnalyzer, documents: DocumentRepository, cases: CaseRepository, courses: CourseRepository,
                 rules: RulesConfigRepository, equivalency: "EquivalencyStage", syllabus_requests: "SyllabusRequestStage",
                 templates: EmailTemplateRepository, sender: "GuardedMailSender", clock: Clock,
                 status_notifier: "IStatusNotifier | None" = None, usage_log: LlmUsageRepository | None = None) -> None:
        self._analyzer = analyzer
        self._documents = documents
        self._cases = cases
        self._courses = courses
        self._rules = rules
        self._equivalency = equivalency
        self._syllabus_requests = syllabus_requests
        self._templates = templates
        self._sender = sender
        self._clock = clock
        self._status_notifier = status_notifier
        self._usage_log = usage_log

    # replacement: the documents arrived later, on a case that already exists (a corrected or extra transcript). They are judged like the
    # first ones, and when one verifies, the earlier documents the student was asked to replace (wrong name, not a transcript, no courses)
    # are marked superseded. Documents that need a person for another reason (scan, Word file, unclear) keep the case with a person.
    def review(self, the_case: CaseRecord, student: ReviewStudent, docs: Sequence[ReviewDocument], replacement: bool = False) -> ReviewOutcome:
        verdicts: list[tuple[ReviewDocument, ContentVerdict]] = []
        deferred = 0
        saved = 0
        config: RulesConfig | None = None

        for doc in docs:
            try:
                a = self._analyzer.analyze(doc.content, doc.file_name, doc.sha256)
                if a.usage is not None and self._usage_log is not None:
                    u = a.usage
                    self._usage_log.record(LlmUsageRow(the_case.case_id, "parse", u.model, u.input_tokens, u.output_tokens, u.cached_tokens,
                                                       int(u.latency.total_seconds() * 1000), doc.file_name))
                if a.kind == AnalysisKind.Unsupported:
                    verdict = content_check.not_readable_yet(doc.file_name)
                else:
                    verdict = content_check.evaluate(doc.file_name, a.kind == AnalysisKind.Scanned, a.transcript, a.report, student.name)
                self._documents.set_content(doc.doc_id, _status_of(verdict.outcome), None if verdict.passed else verdict.internal_reason)
                verdicts.append((doc, verdict))

                # Courses are kept only when the document may be kept (retain), and flagged values are kept flagged, never guessed.
                if verdict.retain and a.transcript is not None and len(a.transcript.courses) > 0:
                    if config is None:
                        config = self._rules.load()
                    saved += self._save_courses(the_case, doc, a, student, config)
            except Exception as ex:
                # The model or the network failed: do not hold or reject anything because of a fault of ours.
                deferred += 1
                log.warning("Content check of %s in %s failed; it will be retried.", doc.file_name, the_case.case_id, exc_info=ex)
                self._documents.set_content(doc.doc_id, "check_failed", type(ex).__name__)

        failing = [v for v in verdicts if not v[1].passed]
        passed = len(verdicts) - len(failing)
        needs_person = any(v[1].needs_person for v in failing)
        ask_student = any(v[1].ask_student for v in failing)

        if replacement:
            batch = {d.doc_id for d in docs}
            earlier = [d for d in self._documents.get_stored(the_case.case_id) if d.doc_id not in batch]
            passed += sum(1 for d in earlier if d.content_status == "verified")
            unresolved = 0
            for d in earlier:
                replaceable = d.content_status in ("name_mismatch", "name_missing", "name_uncertain", "not_a_transcript", "no_courses")
                if replaceable and any(v[1].passed for v in verdicts):
                    self._documents.set_content(d.doc_id, "superseded", f"{d.content_status}; replaced by a verified document")
                elif d.content_status is not None and d.content_status not in ("verified", "superseded"):
                    unresolved += 1   # anything else still open among the earlier documents keeps the case with a person
            if unresolved > 0:
                needs_person = True

        # Held for a person beats held for the student; with no usable document left the student is asked; otherwise the case goes on.
        if needs_person:
            folder, status = "human_review", "HUMAN_REVIEW"
        elif passed == 0 and ask_student:
            folder, status = "needs_info", "NEEDS_INFO"
        elif passed > 0:
            folder, status = "intake", "PARSED"
        else:
            folder, status = "intake", "INTAKE"
        # A person's hold stays until a person releases it: reviewing other documents of the case later must not undo it.
        if the_case.status == "HUMAN_REVIEW" and not replacement:
            folder, status = "human_review", "HUMAN_REVIEW"
        if status != the_case.status:
            self._cases.set_status(the_case.case_id, status)

        # Task 4.1: look for decisions BU already made, once the courses are saved and no person is holding the case.
        lookup = ""
        if saved > 0 and status in ("PARSED", "MATCHING"):
            stage = self._equivalency.run(the_case.case_id, student.program, status)
            status = stage.case_status
            lookup = f", {stage.summary}"

            # every course was already decided by BU: tell the student now (they would otherwise have only the receipt)
            if status == "READY_TO_POST":
                if folder == "intake":
                    folder = "ready_to_post"
                if self._status_notifier is not None:
                    lookup += f", {self._status_notifier.send(the_case.case_id, 'official', False).summary}"

            # Task 4.2: ask for the syllabus of every course that is still a Maybe, in one email.
            if status == "MATCHING":
                request = self._syllabus_requests.run(the_case, student)
                lookup += f", {request.summary}"
                if request.sent:
                    status = "AWAITING_SYLLABUS"
                    if folder == "intake":
                        folder = "awaiting_syllabus"

        sent = False
        messages = [v[1].student_message for v in failing if len(v[1].student_message) > 0]
        if messages:
            first = (split_spaces(student.name) or [None])[0]
            t = self._templates.get("document_issues")
            rendered = template_renderer.render(t.subject_template, t.text_template, t.html_template, {
                "subject": the_case.thread_subject,
                "first_name": first or "",
                "case_id": the_case.case_id,
                "items": [{"message": m} for m in messages],
                "ask_student": ask_student,
                "needs_person": needs_person,
            })
            references: list[str] = []
            if (the_case.student_message_id or "").strip():
                references.append(the_case.student_message_id)
            if (the_case.receipt_message_id or "").strip():
                references.append(the_case.receipt_message_id)
            outcome = self._sender.send(
                OutboundMessage(student.email, rendered.subject, rendered.text, rendered.html,
                                in_reply_to=the_case.receipt_message_id or the_case.student_message_id, references=references),
                "document_issues", the_case.case_id)
            sent = outcome.sent

        distinct = list(dict.fromkeys(v[1].outcome.name for v in failing))
        summary = (f"{passed} document(s) verified, {len(failing)} held ({', '.join(distinct)}), {saved} course(s) saved{lookup}"
                   f"{f', {deferred} check(s) deferred' if deferred > 0 else ''}")
        return ReviewOutcome(folder, status, summary, sent, deferred > 0, saved)

    # Saves every course of the document exactly as printed, runs the rules on each, and stores the outcome with its plain-English reasons.
    def _save_courses(self, the_case: CaseRecord, doc: ReviewDocument, a: DocumentAnalysis, student: ReviewStudent, config: RulesConfig) -> int:
        t = a.transcript
        today = self._clock.today()
        calendar = a.effective_calendar if a.effective_calendar is not None else t.calendar
        # A document that never names its credit system: the pattern of its terms may settle it (disclosed on every row as an assumption).
        assumed: str | None = None
        if calendar.lower() == "unknown":
            inferred, why = calendar_inference.infer([c.term for c in t.courses], [c.credits for c in t.courses])
            if inferred is not None:
                calendar, assumed = inferred, why
        rows: list[CourseRow] = []

        for i, c in enumerate(t.courses):
            flags = [f for f in (a.report.flags if a.report is not None else []) if f.course_index == i + 1]
            kind = CourseKind.TransferredIn if c.source == "transfer" else CourseKind.ExamCredit if c.source == "exam" else CourseKind.Regular
            rule = rules_engine.evaluate(CourseInput(c.code, c.title, c.credits, c.credits_earned, c.grade, c.result, calendar, kind),
                                         StudentInput(student.start_term), today, config)

            # A value that failed its check is kept as printed but never trusted: at least a person looks at the row.
            outcome = rule.eligibility
            reasons = list(rule.reasons)
            if assumed is not None:
                reasons.append(assumed)
            review_flags = [f for f in flags if f.severity == FlagSeverity.Review]
            if review_flags:
                if outcome == Eligibility.Eligible:
                    outcome = Eligibility.NeedsReview
                reasons.extend(f"A value on this row did not pass its check ({f.field}: {f.reason}), so a person will look at it."
                               for f in review_flags)

            rows.append(CourseRow(
                the_case.case_id, doc.doc_id, i + 1, a.institution_id, a.format_id, c.code, c.title, c.credits, c.credits_earned, calendar,
                c.grade, c.result, c.term,
                to_json(c.confidence),
                None if not flags else to_json([{"field": f.field, "reason": f.reason, "severity": f.severity.name} for f in flags]),
                outcome_name(outcome), rule.bu_credits, to_json(reasons), to_json(rule.notes), rule.evaluator_confirms))

        self._courses.replace_for_document(doc.doc_id, rows)
        return len(rows)

    outcome_name = staticmethod(outcome_name)

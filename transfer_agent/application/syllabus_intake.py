"""Port of Services/SyllabusIntake.cs.

Task 4.3: a reply on a case that is waiting for syllabi. Each file (or link) is attached to the one course it belongs to, the request is
marked received, the course moves to SYLLABUS_RECEIVED, and the student gets one acknowledgement that says what was attached and what is
still missing. Nothing is guessed: a file that fits no course, or two, is stored and reported back. Whether the document really is the
syllabus of that course is judged later, by the matcher that reads it (phase 5).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from transfer_agent.agents.documents import pdf_text_extractor
from transfer_agent.domain.equivalency import syllabus_matcher
from transfer_agent.domain.equivalency.syllabus_matcher import AttachKind, SyllabusCandidate
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.syllabus_request_repository import OpenRequest, SyllabusRequestRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.application._util import to_title_case

if TYPE_CHECKING:
    from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
    from transfer_agent.application.document_reviewer import ReviewDocument

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SyllabusReply:
    message_id: str
    references: Sequence[str]
    from_address: str
    body: str


@dataclass(frozen=True, slots=True)
class SyllabusIntakeResult:
    """folder_key: where the student's reply is filed (matching when every syllabus is in, awaiting_syllabus while some are missing,
    human_review when nothing was waiting).
    nothing_waiting: the case asked for no syllabus, so the files are not syllabus replies (the caller reviews them as documents)."""
    summary: str
    folder_key: str
    nothing_waiting: bool = False


def _is_pdf(file_name: str) -> bool:
    return file_name.rstrip(". ").lower().endswith(".pdf")


def _school(s: str | None) -> str:
    return to_title_case((s if s is not None else "your school").lower())


class SyllabusIntake:
    def __init__(self, requests: SyllabusRequestRepository, courses: CourseRepository, documents: DocumentRepository, cases: CaseRepository,
                 templates: EmailTemplateRepository, sender: "GuardedMailSender") -> None:
        self._requests = requests
        self._courses = courses
        self._documents = documents
        self._cases = cases
        self._templates = templates
        self._sender = sender

    def receive(self, the_case: CaseRecord, first_name: str | None, reply: SyllabusReply, docs: Sequence["ReviewDocument"],
                skipped: Sequence[Mapping[str, Any]]) -> SyllabusIntakeResult:
        all_ = self._requests.get_open(the_case.case_id)
        if not all_:
            # Nothing was asked for: a corrected or extra transcript, a late file. The caller reviews the files like any submitted document.
            return SyllabusIntakeResult("no syllabus is outstanding on this case", "human_review", nothing_waiting=True)

        open_ = {r.request_id: r for r in all_}
        candidates = [SyllabusCandidate(r.request_id, r.course_id, r.code) for r in all_]
        attached: list[tuple[OpenRequest, str]] = []
        unmatched: list["ReviewDocument"] = []
        done: set[int] = set()   # requests completed in this reply

        # 1. files: by name, then by the top of the document (PDF), then by elimination
        pending: list["ReviewDocument"] = []
        for d in docs:
            remaining = [c for c in candidates if c.request_id not in done]
            decision = syllabus_matcher.match(d.file_name, None, remaining)
            if decision.kind == AttachKind.NONE and _is_pdf(d.file_name):
                text = pdf_text_extractor.extract_with_timeout(d.content)
                if text.success:
                    decision = syllabus_matcher.match(d.file_name, text.text, remaining)
            c = decision.candidate
            if c is not None and c.request_id not in done:
                done.add(c.request_id)
                self._attach_file(c, d, decision.reason)
                attached.append((open_[c.request_id], "the file " + d.file_name))
            elif c is not None:
                self._documents.set_kind(d.doc_id, "syllabus")   # a second file for a course already covered
            else:
                pending.append(d)
        left = [c for c in candidates if c.request_id not in done]
        if len(pending) == 1 and len(left) == 1 and len(docs) == 1:
            # one file, one course still open, and the file named no other course: by elimination
            self._attach_file(left[0], pending[0], "the only file, and the only course still waiting")
            done.add(left[0].request_id)
            attached.append((open_[left[0].request_id], "the file " + pending[0].file_name + " (the only one still missing)"))
            pending.clear()
        for d in pending:
            self._documents.set_kind(d.doc_id, "unassigned")
            unmatched.append(d)

        # 2. links, only when they stand next to a course code
        loose_links: list[str] = []
        for link in syllabus_matcher.links(reply.body):
            decision = syllabus_matcher.match_link(link, [c for c in candidates if c.request_id not in done])
            c = decision.candidate
            if c is not None and c.request_id not in done:
                done.add(c.request_id)
                self._requests.mark_received(c.request_id, None, link.url)
                self._courses.set_status(c.course_id, "SYLLABUS_RECEIVED")
                attached.append((open_[c.request_id], "your link"))
            elif c is None and syllabus_matcher.has_course_link(link.line):
                loose_links.append(link.url)

        # 3. what is still missing decides the case status and the folder
        missing = [r for r in all_ if r.request_id not in done]
        all_in = len(missing) == 0
        if done:
            self._cases.set_status(the_case.case_id, "MATCHING" if all_in else "AWAITING_SYLLABUS")

        # 4. one acknowledgement
        template = self._templates.get("syllabus_received")
        example_code = missing[0].code if missing else all_[0].code
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "subject": the_case.thread_subject,
            "first_name": first_name or "",
            "case_id": the_case.case_id,
            "example": example_code.strip() if example_code is not None else "CS 101",
            "received": [{"code": a.code, "title": a.title, "school": _school(a.school), "what": what} for a, what in attached],
            "unmatched": [{"name": u.file_name} for u in unmatched],
            "loose_links": loose_links,
            "skipped": list(skipped),
            "missing": [{"code": r.code, "title": r.title, "school": _school(r.school)} for r in missing],
        })
        sent = self._sender.send(
            OutboundMessage(reply.from_address, rendered.subject, rendered.text, rendered.html,
                            in_reply_to=reply.message_id, references=[*reply.references, reply.message_id]),
            "syllabus_received", the_case.case_id)
        if not sent.sent:
            log.warning("Syllabus acknowledgement for %s was not sent: %s", the_case.case_id, sent.blocked_reason)

        summary = (f"{len(done)} syllabus(es) attached ({', '.join(a.code or '' for a, _ in attached)}); {len(unmatched)} file(s) fit no course; {len(missing)} still missing"
                   + ("; acknowledgement sent" if sent.sent else f"; acknowledgement NOT sent ({sent.blocked_reason})"))
        return SyllabusIntakeResult(summary, "matching" if all_in else "awaiting_syllabus")

    def _attach_file(self, c: SyllabusCandidate, d: "ReviewDocument", why: str) -> None:
        self._requests.mark_received(c.request_id, d.doc_id, None)
        self._courses.set_status(c.course_id, "SYLLABUS_RECEIVED")
        self._documents.set_kind(d.doc_id, "syllabus")
        self._documents.set_content(d.doc_id, "syllabus_attached", why)

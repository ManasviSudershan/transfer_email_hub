"""Port of InfoAnswerStage.cs.

The other half of the evaluator's INFO decision: the student answers the question (text, files, or both). The answer is kept with the course(s) that were
waiting for it, the student is thanked, the course(s) go back to the evaluator in a NEW packet (the old one is superseded) that shows the answer, and
the answer files are attached. Nothing here decides anything.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from transfer_agent.domain.decisions import reply_parser
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.info_answer_repository import InfoAnswerRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import InboundMessage, OutboundMessage
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender

from transfer_agent.application.packet_stage import IPacketDispatcher

if TYPE_CHECKING:  # owned by another port
    from transfer_agent.application.document_reviewer import ReviewDocument

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class InfoAnswerResult:
    summary: str
    folder_key: str


class InfoAnswerStage:
    def __init__(self, courses: CourseRepository, cases: CaseRepository, answers: InfoAnswerRepository, documents: DocumentRepository,
                 templates: EmailTemplateRepository, sender: GuardedMailSender, packets: IPacketDispatcher) -> None:
        self._courses = courses
        self._cases = cases
        self._answers = answers
        self._documents = documents
        self._templates = templates
        self._sender = sender
        self._packets = packets

    def waiting(self, case_id: str) -> bool:
        return any(r.status == "INFO_REQUESTED" for r in self._courses.get_for_matching(case_id))

    def receive(self, the_case: CaseRecord, first_name: str | None, m: InboundMessage, docs: Sequence["ReviewDocument"]) -> InfoAnswerResult:
        waiting = [r for r in self._courses.get_for_matching(the_case.case_id) if r.status == "INFO_REQUESTED"]
        text = reply_parser.own_text(m.text_body)
        if len(waiting) == 0:
            return InfoAnswerResult("no question is waiting for an answer", "human_review")
        if len(text) == 0 and len(docs) == 0:
            return InfoAnswerResult("the reply has no text and no file, so it was not treated as an answer", "human_review")

        for r in waiting:
            self._answers.add(the_case.case_id, r.course_id, m.message_id, text if len(text) > 0 else None)
        for d in docs:
            self._documents.set_kind(d.doc_id, "info_answer")
        for r in waiting:
            self._courses.set_status(r.course_id, "MATCH_PROPOSED")
        self._cases.set_status(the_case.case_id, "READY_FOR_EVALUATOR")

        t = self._templates.get("info_received")
        rendered = template_renderer.render(t.subject_template, t.text_template, t.html_template, {
            "subject": the_case.thread_subject, "first_name": first_name or "", "case_id": the_case.case_id,
            "course": " and ".join(f"{r.code or ''} {r.title or ''}".strip() for r in waiting),
        })
        ack = self._sender.send(OutboundMessage(m.from_address, rendered.subject, rendered.text, rendered.html, in_reply_to=m.message_id,
                                                references=[*m.references, m.message_id]), "info_received", the_case.case_id)
        if not ack.sent:
            log.warning("Thank-you for the answer on %s was not sent: %s", the_case.case_id, ack.blocked_reason)

        dispatch = self._packets.run_for_case(the_case.case_id)
        return InfoAnswerResult(
            f"answer kept for {len(waiting)} course(s) ({len(docs)} file(s)); {'student thanked' if ack.sent else 'thank-you NOT sent'}; evaluators: {dispatch.summary}",
            "with_evaluator")

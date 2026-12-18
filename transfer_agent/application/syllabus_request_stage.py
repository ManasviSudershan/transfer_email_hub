"""Port of Services/SyllabusRequestStage.cs.

Task 4.2 (T4): ONE email listing only the courses that need a syllabus, grouped by school, with what a good syllabus contains, where to
look first, and (for a school new to us) an invitation to send a catalogue link instead. Courses already covered by an earlier BU decision
are listed too, so the student knows nothing is needed for them. Each requested course becomes AWAITING_SYLLABUS and is logged in
syllabus_requests; the case becomes AWAITING_SYLLABUS. A course is asked for once: running the stage again sends nothing new.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.application._util import format_fixed, split_spaces, to_title_case

if TYPE_CHECKING:
    from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
    from transfer_agent.application.document_reviewer import ReviewStudent

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RequestResult:
    sent: bool
    requested: int
    summary: str


def _title(name: str) -> str:
    return to_title_case(name.lower())


class SyllabusRequestStage:
    def __init__(self, courses: CourseRepository, requests: SyllabusRequestRepository, institutions: EquivalencyRepository,
                 catalog: CatalogRepository, cases: CaseRepository, templates: EmailTemplateRepository, sender: "GuardedMailSender") -> None:
        self._courses = courses
        self._requests = requests
        self._institutions = institutions
        self._catalog = catalog
        self._cases = cases
        self._templates = templates
        self._sender = sender

    def run(self, the_case: CaseRecord, student: "ReviewStudent") -> RequestResult:
        rows = self._courses.get_for_matching(the_case.case_id)
        needed = [r for r in rows if r.status == "MAYBE"]
        if not needed:
            return RequestResult(False, 0, "no course needs a syllabus")

        # the term of each course (the match rows do not carry it)
        terms = {(c.doc_id, c.row_no): c.term for c in self._courses.get_by_case(the_case.case_id)}
        schools = self._institutions.get_institutions([r.institution_id for r in rows if r.institution_id is not None])
        bu_titles = self._catalog.get_bu_titles()

        def school(inst_id: str | None) -> str:
            s = schools.get(inst_id) if inst_id is not None else None
            return s.name if s is not None else "Your school"

        by_school: dict[str, list] = {}
        for r in needed:
            by_school.setdefault(r.institution_id or "", []).append(r)
        groups = []
        for key in sorted(by_school, key=lambda k: school(k).lower()):
            groups.append({
                "school": _title(school(key)),
                "courses": [{"code": r.code, "title": r.title,
                             "term": _title(t) if (t := terms.get((r.doc_id, r.row_no))) else None} for r in by_school[key]],
            })

        matched = [{
            "code": r.code, "title": r.title, "school": _title(school(r.institution_id)), "bu_course": r.bu_course,
            "bu_title": bu_titles[r.bu_course] if r.bu_course is not None and r.bu_course in bu_titles else "",
            "bu_credits": format_fixed(r.credits_bu, 2) if r.credits_bu is not None else "",
        } for r in rows if r.status == "MATCHED"]

        new_schools = list(dict.fromkeys(
            _title(school(r.institution_id)) for r in needed
            if r.institution_id is None or not (r.institution_id in schools and schools[r.institution_id].verified)))

        template = self._templates.get("syllabus_request")
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "subject": the_case.thread_subject,
            "first_name": (split_spaces(student.name) or [""])[0],
            "case_id": the_case.case_id,
            "matched": matched,
            "groups": groups,
            "example": needed[0].code.strip() if needed[0].code is not None else "CS 101",
            "any_new_school": len(new_schools) > 0,
            "new_schools": " and ".join(new_schools),
        })

        references: list[str] = []
        if (the_case.student_message_id or "").strip():
            references.append(the_case.student_message_id)
        if (the_case.receipt_message_id or "").strip():
            references.append(the_case.receipt_message_id)
        sent = self._sender.send(
            OutboundMessage(student.email, rendered.subject, rendered.text, rendered.html,
                            in_reply_to=the_case.receipt_message_id or the_case.student_message_id, references=references),
            "syllabus_request", the_case.case_id)

        if not sent.sent:
            # Nothing is marked as requested, so a later run asks again instead of silently never asking.
            log.warning("Syllabus request for %s was not sent: %s", the_case.case_id, sent.blocked_reason)
            return RequestResult(False, 0, f"syllabus request NOT sent ({sent.blocked_reason})")

        for r in needed:
            self._requests.add(the_case.case_id, r.course_id)
            self._courses.set_status(r.course_id, "AWAITING_SYLLABUS")
        self._cases.set_status(the_case.case_id, "AWAITING_SYLLABUS")
        return RequestResult(True, len(needed), f"syllabus requested for {len(needed)} course(s): {', '.join(r.code or '' for r in needed)}")

"""Port of CaseTools.cs: looking at a case, and retrying the content check of documents that could not be checked because of a fault of ours
(model down, network). Registered in the container as `case_tools` (used by --case, --review-case and --match-case)."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Iterator

from transfer_agent.application.document_reviewer import ReviewDocument, ReviewStudent
from transfer_agent.cli.diagnostics._common import fixed, ljust, percent0, rjust, up_to_two


class CaseTools:
    def __init__(self, cases: Any, identities: Any, documents: Any, courses: Any, files: Any, reviewer: Any, match_repository: Any = None) -> None:
        self._cases = cases
        self._identities = identities
        self._documents = documents
        self._courses = courses
        self._files = files
        self._reviewer = reviewer
        self._matches = match_repository

    def retry(self, case_id: str) -> str:
        """Re-runs the review for documents that were never checked or whose check failed. Documents that already have a result are left alone,
        so a retry never sends the student a second notice about something already reported."""
        the_case = self._cases.find(case_id)
        if the_case is None:
            return f"No case {case_id}."
        student = self._identities.find_by_bu_id(the_case.bu_id)
        if student is None:
            return f"The student of {case_id} is not in the roster."

        pending = self._documents.get_pending_review(case_id)
        if not pending:
            return f"{case_id}: no document is waiting for a check."

        docs = [ReviewDocument(d.doc_id, d.file_name, self._files.read(d.path), d.sha256) for d in pending]
        # a held case: a verified document replaces the problem ones that the student was asked to replace
        review = self._reviewer.review(the_case, ReviewStudent(student.name or "", student.email or "", student.start_term, student.program), docs,
                                       replacement=the_case.status == "HUMAN_REVIEW")
        return f"{case_id}: {review.summary}. Case status: {review.case_status}."

    def describe(self, case_id: str) -> str:
        the_case = self._cases.find(case_id)
        if the_case is None:
            return f"No case {case_id}."

        lines = [f'{the_case.case_id}  status {the_case.status}  student {the_case.bu_id}  subject "{the_case.thread_subject}"', "Documents:"]
        for d in self._documents.get_stored(case_id):
            lines.append(f"  {d.file_name}  [{d.content_status or 'not checked yet'}]{'' if d.content_reason is None else '  ' + d.content_reason}")

        lines.append("Courses:")
        rows = self._courses.get_by_case(case_id)
        matches = {(m.doc_id, m.row_no): m for m in self._courses.get_for_matching(case_id)}
        recommendations = {} if self._matches is None else {r.course_id: r for r in self._matches.get_by_case(case_id)}
        if not rows:
            lines.append("  none saved")
        for c in rows:
            m = matches.get((c.doc_id, c.row_no))
            credits = "" if c.credits_raw is None else up_to_two(c.credits_raw)
            bu = fixed(c.credits_bu, 2) if c.credits_bu is not None else "-"
            lines.append(f"  {ljust(c.code, 10)} {ljust(c.calendar, 9)} {rjust(credits, 5)} cr  {ljust(c.grade, 3)} {ljust(c.term, 24)} -> {ljust(c.rule_outcome, 12)} "
                         f"BU credits {rjust(bu, 5)}  {ljust((m.status if m is not None else None) or 'PARSED', 8)} "
                         f"{'' if m is None or m.bu_course is None else '= ' + m.bu_course}{'  (evaluator confirms)' if c.evaluator_confirms else ''}")
            for reason in json.loads(c.rule_reasons_json or "[]") or []:
                lines.append(f"        - {reason}")
            if m is not None and m.course_id in recommendations:
                lines.extend(_describe_recommendation(recommendations[m.course_id]))
        return "\n".join(lines)


def _describe_recommendation(r: Any) -> Iterator[str]:
    """What an evaluator would be shown for a course: the recommendation, why, the checks that changed it, and the quoted evidence."""
    closest = "" if r.closest_course is None else ", closest " + r.closest_course
    yield f"        => recommendation: {r.kind}{'' if r.bu_course is None else ' ' + r.bu_course}  ({r.confidence} confidence, {r.source}{closest})"
    if r.summary and r.summary.strip():
        yield f"           {r.summary}"
    doc = json.loads(r.decision_json)
    for a in doc.get("adjustments") or []:
        yield f"           ! {a}"
    shown = [a for a in doc.get("assessments") or [] if len(a["verified_overlap"]) > 0][:2]
    for a in shown:
        yield (f"           {a['bu_course']}: {percent0(Decimal(str(a['coverage'])))} covered, {len(a['verified_overlap'])} verified overlap(s), "
               f"level {a['level_check']}")
        for o in a["verified_overlap"][:2]:
            yield f"             \"{o['student_quote']}\"  ~  \"{o['bu_quote']}\""

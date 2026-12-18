"""Port of StudentPortal.cs: what a signed-in student sees.

Their own cases, each course with where it stands and, once the BU faculty member has decided, the result. It is built from the same case
snapshot and the same wording rules as the status emails (status_report), so the website and the emails never disagree. A case is only
ever looked up by the signed-in student's BU id: the browser never names a case or a student.
"""
from __future__ import annotations

from typing import Any

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.status import status_report
from transfer_agent.domain.status.status_report import CourseState

STEPS = ["Received", "Courses reviewed", "Syllabi in", "With BU faculty", "Decision"]


def _sentence(note: str | None) -> str:
    """The note is a fragment written for the middle of an email sentence: start it with a capital and end it with a full stop."""
    if note is None or not note.strip():
        return ""
    n = note.strip()
    return n[0].upper() + n[1:] + ("" if n.endswith(".") else ".")


class StudentPortalService:
    def __init__(self, logins, snapshots, catalog, identities, mail, clock: Clock | None = None) -> None:
        self._logins = logins
        self._snapshots = snapshots      # CaseSnapshotLoader
        self._catalog = catalog
        self._identities = identities
        self._mail = mail                # MailOptions
        self._clock = clock or Clock()

    def data(self, bu_id: str) -> dict[str, Any] | None:
        student = self._identities.find_by_bu_id(bu_id)
        if student is None:
            return None
        titles = self._catalog.get_bu_titles()
        today = self._clock.now()

        cases: list[dict[str, Any]] = []
        for case_id in self._logins.get_student_case_ids(bu_id):
            snap = self._snapshots.load(case_id)
            if snap is None or (snap.case.bu_id or "").lower() != bu_id.lower():
                continue   # never show anything that is not this student's
            to_status = getattr(self._snapshots, "to_status_course", None)
            if to_status is None:   # a module-level function in services/case_snapshot.py
                from transfer_agent.application.case_snapshot import to_status_course as to_status
            courses = [(c, to_status(c, titles)) for c in snap.courses]
            summary = status_report.build([sc for _, sc in courses])

            # five steps: the first ones are done, the next one is where the case is now
            waiting_on_student = any(sc.state in (CourseState.AwaitingSyllabus, CourseState.NeedsStudent) for _, sc in courses)
            started = any(sc.state in (CourseState.WithEvaluator, CourseState.Secured, CourseState.Elective, CourseState.Denied) for _, sc in courses)
            done = 1 if not courses else 5 if summary.complete else 2 if waiting_on_student else 4 if started else 3
            steps = [{"label": label, "state": "done" if i < done else "current" if i == done else "todo"} for i, label in enumerate(STEPS)]

            cases.append({
                "caseId": case_id, "openedUtc": snap.case.created_at,   # None only if a record was built by hand
                "headline": status_report.headline(summary), "complete": summary.complete,
                "securedCredits": status_report.credits(summary.secured_credits), "steps": steps,
                "courses": [self._describe(sc, c, today) for c, sc in courses],
            })
        parts = (student.name or "").split()
        return {"student": {"firstName": parts[0] if parts else "", "program": student.program},
                "intakeEmail": self._mail.user, "cases": cases}

    @staticmethod
    def _describe(c, snap, today) -> dict[str, Any]:
        days = None if c.since is None else max(0, (today.date() - c.since.date()).days)

        def since() -> str:
            return "" if days is None else " since today" if days == 0 else f" for {days} day{'' if days == 1 else 's'}"

        credits = status_report.credits
        st = c.state
        if st == CourseState.Secured:
            tone, label, detail = "ok", "Credit approved", f"{c.bu_course} {c.bu_title} · {credits(c.credits or 0)} BU credits".replace("  ", " ")
        elif st == CourseState.Elective:
            tone, label, detail = "ok", "Accepted as elective credit", f"{credits(c.credits or 0)} BU credits"
        elif st == CourseState.Denied:
            tone, label, detail = "no", "Not accepted", _sentence(c.note)
        elif st == CourseState.NotEligible:
            tone, label, detail = "no", "Not eligible for transfer credit", _sentence(c.note)
        elif st == CourseState.WithEvaluator:
            tone, label, detail = "wait", "With a BU faculty member", f"Decisions usually take about 5 working days. It has been with them{since()}."
        elif st == CourseState.AwaitingSyllabus:
            tone, label, detail = "act", "We need your syllabus", f"Please reply to our email with the syllabus for this course. We asked{since()}."
        elif st == CourseState.NeedsStudent:
            tone, label, detail = "act", "A BU faculty member has a question", f"Please reply to the earlier email{since()}."
        else:
            tone, label, detail = "wait", "Being prepared for review", "We are comparing this course with BU's."
        cr = None if snap.credits_raw is None else f"{credits(snap.credits_raw)} {snap.calendar or ''} credits".replace("  ", " ")
        return {"code": c.code, "title": c.title, "school": c.school, "term": snap.term, "grade": snap.grade,
                "credits": cr, "tone": tone, "label": label, "detail": detail}

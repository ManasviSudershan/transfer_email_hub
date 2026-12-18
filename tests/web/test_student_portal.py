from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS

from transfer_agent.domain.status.status_report import CourseState, StatusCourse
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.web.student_portal import StudentPortalService, _sentence
from .fakes import FakeIdentities, FakeLogins, MutableClock


def dt(*a):
    return datetime(*a, tzinfo=timezone.utc)


NOW = dt(2026, 3, 10, 15)


def course(code, state, **kw):
    return NS(code=code, state=state, credits_raw=kw.pop("credits_raw", Decimal("4")), calendar=kw.pop("calendar", "semester"), term="Fall 2025",
              grade="A", title=kw.get("title"), school="Lakeshore", note=kw.get("note"), since=kw.get("since"), bu_course=kw.get("bu_course"),
              bu_title=kw.get("bu_title"), bu_credits=kw.get("bu_credits"))


class Loader:
    def __init__(self, snaps):
        self.snaps = snaps

    def load(self, case_id):
        return self.snaps.get(case_id)

    @staticmethod
    def to_status_course(c, titles):
        return StatusCourse(c.code, c.title, c.school, c.state, c.bu_credits, c.bu_course, titles.get(c.bu_course), c.note, c.since)


class Catalog:
    def get_bu_titles(self):
        return {"CAS CS 112": "Intro to Computer Science 2"}


def svc(courses, owner="U1234"):
    snap = NS(case=NS(bu_id=owner, created_at=dt(2026, 2, 1)), courses=courses)
    return StudentPortalService(FakeLogins(), Loader({"TC-2026-0001": snap}), Catalog(), FakeIdentities(), MailOptions(user="intake@example.org"), MutableClock(NOW))


def test_sentence():
    assert _sentence(None) == "" and _sentence("  ") == ""
    assert _sentence(" the grade is below C ") == "The grade is below C."
    assert _sentence("already done.") == "Already done."


def test_unknown_student_is_none():
    assert svc([]).data("U9999") is None


def test_case_belonging_to_someone_else_is_skipped():
    assert svc([course("A", CourseState.Secured)], owner="u9999").data("U1234")["cases"] == []


def test_no_courses_first_step_current():
    d = svc([]).data("U1234")
    assert d["student"] == {"firstName": "Jordan", "program": "CAS Computer Science"} and d["intakeEmail"] == "intake@example.org"
    c = d["cases"][0]
    assert [s["state"] for s in c["steps"]] == ["done", "current", "todo", "todo", "todo"]
    assert [s["label"] for s in c["steps"]] == ["Received", "Courses reviewed", "Syllabi in", "With BU faculty", "Decision"]
    assert c["caseId"] == "TC-2026-0001" and c["openedUtc"] == dt(2026, 2, 1)
    assert c["complete"] is True and "headline" in c


def test_mixed_case_courses_tones_and_steps():
    courses = [
        course("CIS 210", CourseState.Secured, title="Data Structures", bu_course="CAS CS 112", bu_credits=Decimal("4")),
        course("ART 1", CourseState.Elective, bu_credits=Decimal("2")),
        course("BIO 9", CourseState.Denied, note="no lab"),
        course("ENG 1", CourseState.NotEligible, note="grade is below C."),
        course("MAT 1", CourseState.WithEvaluator, since=dt(2026, 3, 7, 23)),
        course("PHY 1", CourseState.AwaitingSyllabus, since=dt(2026, 3, 10, 1)),
        course("CHE 1", CourseState.NeedsStudent, since=dt(2026, 3, 9)),
        course("HIS 1", CourseState.Reviewing, credits_raw=None),
    ]
    c = svc(courses).data("U1234")["cases"][0]
    by = {k["code"]: k for k in c["courses"]}
    assert by["CIS 210"] == {"code": "CIS 210", "title": "Data Structures", "school": "Lakeshore", "term": "Fall 2025", "grade": "A", "credits": "4 semester credits",
                             "tone": "ok", "label": "Credit approved", "detail": "CAS CS 112 Intro to Computer Science 2 · 4 BU credits"}
    assert (by["ART 1"]["tone"], by["ART 1"]["label"], by["ART 1"]["detail"]) == ("ok", "Accepted as elective credit", "2 BU credits")
    assert (by["BIO 9"]["tone"], by["BIO 9"]["label"], by["BIO 9"]["detail"]) == ("no", "Not accepted", "No lab.")
    assert (by["ENG 1"]["label"], by["ENG 1"]["detail"]) == ("Not eligible for transfer credit", "Grade is below C.")
    assert by["MAT 1"]["detail"] == "Decisions usually take about 5 working days. It has been with them for 3 days." and by["MAT 1"]["tone"] == "wait"
    assert by["PHY 1"]["detail"] == "Please reply to our email with the syllabus for this course. We asked since today." and by["PHY 1"]["tone"] == "act"
    assert by["CHE 1"]["detail"] == "Please reply to the earlier email for 1 day." and by["CHE 1"]["label"] == "A BU faculty member has a question"
    assert by["HIS 1"]["credits"] is None and by["HIS 1"]["tone"] == "wait" and by["HIS 1"]["detail"] == "We are comparing this course with BU's."
    # a student is waiting on a syllabus: step 2 (index 2) is the current one
    assert [s["state"] for s in c["steps"]] == ["done", "done", "current", "todo", "todo"]
    assert c["securedCredits"] == "6" and c["complete"] is False


def test_steps_with_evaluator_and_complete():
    ev = svc([course("A", CourseState.WithEvaluator), course("B", CourseState.Reviewing)]).data("U1234")["cases"][0]
    assert [s["state"] for s in ev["steps"]] == ["done", "done", "done", "done", "current"]
    prep = svc([course("A", CourseState.Reviewing)]).data("U1234")["cases"][0]
    assert [s["state"] for s in prep["steps"]] == ["done", "done", "done", "current", "todo"]
    fin = svc([course("A", CourseState.Secured, bu_course="X", bu_credits=Decimal("4"))]).data("U1234")["cases"][0]
    assert [s["state"] for s in fin["steps"]] == ["done"] * 5 and fin["complete"] is True

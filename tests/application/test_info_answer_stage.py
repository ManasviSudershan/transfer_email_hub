from __future__ import annotations

from decimal import Decimal

from transfer_agent.data.repositories.case_repository import CaseRecord
from transfer_agent.data.repositories.course_repository import CourseMatchRow
from transfer_agent.application.info_answer_stage import InfoAnswerResult, InfoAnswerStage
from transfer_agent.application.packet_stage import PacketRunResult

from .support_stage_fakes import FakeSender, FakeTemplates, make_message, ns


def _row(cid, status):
    return CourseMatchRow(cid, "C1", 1, cid, "I", f"X{cid}", f"T{cid}", Decimal(3), "eligible", Decimal(3), status, None, None, None, None)


def _stage(statuses, sender=None):
    log = ns(answers=[], kinds=[], statuses={}, case=None, dispatched=[])
    courses = ns(get_for_matching=lambda cid: [_row(i, s) for i, s in enumerate(statuses, 1)], set_status=lambda i, s: log.statuses.__setitem__(i, s))
    cases = ns(set_status=lambda cid, s: setattr(log, "case", s))
    answers = ns(add=lambda *a: log.answers.append(a))
    documents = ns(set_kind=lambda d, k: log.kinds.append((d, k)))
    packets = ns(run_for_case=lambda cid: log.dispatched.append(cid) or PacketRunResult(1, 2, "1 packet(s) sent covering 2 course(s)"))
    sender = sender or FakeSender()
    # the template has no "info_received" entry in the shared fakes: add a trivial one
    from .support_stage_fakes import TEMPLATES
    TEMPLATES.setdefault("info_received", ("{{ subject }}", "Thanks {{ first_name }}: {{ course }}", None))
    return InfoAnswerStage(courses, cases, answers, documents, FakeTemplates(), sender, packets), log, sender


CASE = CaseRecord("C1", "U1", "AWAITING_STUDENT", "Transfer", "s", None, None)


def test_waiting():
    stage, _, _ = _stage(["INFO_REQUESTED", "APPROVED"])
    assert stage.waiting("C1") is True
    assert _stage(["APPROVED"])[0].waiting("C1") is False


def test_receive_keeps_answer_thanks_student_and_dispatches_a_new_packet():
    stage, log, sender = _stage(["INFO_REQUESTED", "APPROVED", "INFO_REQUESTED"])
    m = make_message(body="The lab is 3 hours.\n> quoted\nOn Mon wrote:\nold", sender="stu@example.com")
    result = stage.receive(CASE, "Sam", m, [ns(doc_id=9), ns(doc_id=10)])
    assert result == InfoAnswerResult("answer kept for 2 course(s) (2 file(s)); student thanked; evaluators: 1 packet(s) sent covering 2 course(s)", "with_evaluator")
    assert log.answers == [("C1", 1, "m1", "The lab is 3 hours."), ("C1", 3, "m1", "The lab is 3 hours.")]
    assert log.kinds == [(9, "info_answer"), (10, "info_answer")]
    assert log.statuses == {1: "MATCH_PROPOSED", 3: "MATCH_PROPOSED"} and log.case == "READY_FOR_EVALUATOR" and log.dispatched == ["C1"]
    msg, kind, case_id = sender.sent[0]
    assert kind == "info_received" and msg.to == "stu@example.com" and msg.text_body == "Thanks Sam: X1 T1 and X3 T3"


def test_receive_guards():
    stage, log, _ = _stage(["APPROVED"])
    assert stage.receive(CASE, "Sam", make_message(body="hi"), []) == InfoAnswerResult("no question is waiting for an answer", "human_review")
    stage, log, _ = _stage(["INFO_REQUESTED"])
    assert stage.receive(CASE, "Sam", make_message(body=""), []).summary == "the reply has no text and no file, so it was not treated as an answer"
    assert log.answers == [] and log.dispatched == []


def test_files_only_answer_and_blocked_thank_you():
    stage, log, _ = _stage(["INFO_REQUESTED"], FakeSender(block=True))
    r = stage.receive(CASE, None, make_message(body=""), [ns(doc_id=4)])
    assert r.summary == "answer kept for 1 course(s) (1 file(s)); thank-you NOT sent; evaluators: 1 packet(s) sent covering 2 course(s)"
    assert log.answers == [("C1", 1, "m1", None)]

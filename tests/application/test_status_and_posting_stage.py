from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal

from transfer_agent.domain.clock import FixedClock
from transfer_agent.domain.rules.rules_config import RulesConfig
from transfer_agent.data.repositories.case_repository import CaseRecord
from transfer_agent.data.repositories.decision_repository import ConfirmedDecision
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.application.case_snapshot import CaseSnapshot, CourseSnapshot
from transfer_agent.application.posting_stage import CloseResult, PostingRunResult, PostingStage, StaffDirectory
from transfer_agent.application.status_stage import IStatusNotifier, StatusSendResult, StatusStage

from .support_stage_fakes import FakeSender, FakeTemplates, ns

NOW = datetime(2026, 3, 4, 10, 30, tzinfo=timezone.utc)


def _course(cid, status, **kw):
    base = dict(course_id=cid, code=f"X{cid}", title=f"Title {cid}", school="Lakeshore", term="Fall 2025", grade="A", credits_raw=Decimal(4), calendar="semester",
                status=status, rule_outcome="eligible", credits_bu=Decimal("4.00"), bu_course=None, match_source=None, institution_id="INST", first_rule_reason=None,
                decision=None, requested_at=None, packet_sent_at=None, proposed_bu_course=None)
    base.update(kw)
    return CourseSnapshot(**base)


def _snap(courses, status="DECISION_RECEIVED", student_email="stu@example.com"):
    case = CaseRecord("BU-TC-2026-0001", "U1", status, "Transfer credit", "stu-mid", None, "rcpt-mid")
    student = SenderIdentity(True, False, "U1", "Sam Student", "Fall 2025", student_email, "CAS CS")
    return CaseSnapshot(case, student, courses)


class _Loader:
    def __init__(self, snap):
        self.snap = snap

    def load(self, case_id):
        return self.snap if self.snap is not None and case_id == self.snap.case.case_id else None


class _Rules:
    def get_all(self):
        return [ns(key="staff.posting_email", value="A@bu.example; b@bu.example,, a@bu.example"), ns(key="staff.posting_every_hours", value="6"),
                ns(key="program.group_c.marker", value="BU only")]

    def load(self):
        return RulesConfig.from_settings([])


class _Status:
    def __init__(self, last=None, batch_at=None, ready=None):
        self.signature = last
        self.recorded = []
        self.batch_at = batch_at
        self.ready = ready or []
        self.batches = []

    def last_signature(self, case_id):
        return self.signature

    def record_notification(self, case_id, signature, reason):
        self.recorded.append((case_id, signature, reason))

    def last_batch_at(self):
        return self.batch_at

    def get_cases_ready_to_post(self):
        return self.ready

    def get_posted_course_ids(self, case_id):
        return []

    def add_batch(self, recipient, message_id, items):
        self.batches.append((recipient, message_id, items))


CATALOG = ns(get_bu_titles=lambda: {"CAS CS 112": "Data Structures"}, get_bu_catalog=lambda: [])


def _status_stage(snap, status=None, sender=None):
    status = status or _Status()
    sender = sender or FakeSender()
    return StatusStage(_Loader(snap), status, CATALOG, _Rules(), FakeTemplates(), sender, FixedClock(NOW)), status, sender


def test_status_update_is_sent_once_and_recorded():
    decision = ConfirmedDecision(1, "Approve", "CAS CS 112", Decimal("4.00"), None, NOW, "eval@bu.example")
    snap = _snap([_course(1, "APPROVED", bu_course="CAS CS 112", decision=decision), _course(2, "WITH_EVALUATOR")])
    stage, status, sender = _status_stage(snap)
    assert isinstance(stage, IStatusNotifier)
    result = stage.send("BU-TC-2026-0001", "decision")
    assert result.sent and result.summary == "status update sent"
    message, kind, case_id = sender.sent[0]
    assert kind == "status_update" and message.to == "stu@example.com" and message.in_reply_to == "rcpt-mid"
    assert list(message.references) == ["stu-mid", "rcpt-mid"]
    assert message.text_body == "A BU faculty member has made a decision on some of your courses. 1 of 2 courses decided 4"
    expected_sig = hashlib.sha256(b"1:APPROVED:CAS CS 112:Approve:4.00|2:WITH_EVALUATOR:::").hexdigest()
    assert status.recorded == [("BU-TC-2026-0001", expected_sig, "decision")]
    # same news again: not sent unless forced
    status.signature = expected_sig
    again = stage.send("BU-TC-2026-0001", "decision")
    assert again == StatusSendResult(False, "the student already has this news")
    assert stage.send("BU-TC-2026-0001", "question", force=True).sent is True


def test_status_no_case_or_no_email_and_blocked_send():
    stage, _, _ = _status_stage(None)
    assert stage.send("BU-TC-2026-0001", "question").summary == "no such case or no student email"
    stage, _, _ = _status_stage(_snap([_course(1, "WITH_EVALUATOR")], student_email=None))
    assert stage.preview("BU-TC-2026-0001") is None
    stage, status, _ = _status_stage(_snap([_course(1, "WITH_EVALUATOR")]), sender=FakeSender(block=True))
    r = stage.send("BU-TC-2026-0001", "question")
    assert r.sent is False and r.summary == "status update NOT sent (blocked for the test)" and status.recorded == []


def test_status_intro_wording():
    snap = _snap([_course(1, "MATCHED", bu_course="CAS CS 112")])
    stage, _, _ = _status_stage(snap)
    assert stage.preview("BU-TC-2026-0001").text.startswith("Here is where your transfer credit stands.")
    assert _status_stage(snap)[0]._build("BU-TC-2026-0001", "official")[1].text.startswith("BU has already decided every one of your courses")


def test_staff_directory_splits_lowers_and_dedupes():
    d = StaffDirectory(_Rules())
    assert d.posting_addresses() == ["a@bu.example", "b@bu.example"]
    assert d.is_staff("  B@BU.EXAMPLE ") and not d.is_staff("c@bu.example")


def _posting(snap, ready=("BU-TC-2026-0001",), batch_at=None):
    status = _Status(ready=list(ready), batch_at=batch_at)
    cases = ns(statuses=[], set_status=lambda cid, s: cases.statuses.append((cid, s)))
    equiv = ns(find_approval=lambda inst, code, credits, bu: ns(approved_by="Dr Old", approved_at=NOW, equivalency_id=42))
    sender = FakeSender()
    rules = _Rules()
    stage = PostingStage(_Loader(snap), status, cases, CATALOG, equiv, rules, StaffDirectory(rules), FakeTemplates(), sender, FixedClock(NOW))
    return stage, status, cases, sender


def test_posting_run_sends_csv_to_each_staff_address_and_marks_posting_sent():
    decision = ConfirmedDecision(1, "Approve", "CAS CS 112", Decimal("4"), None, NOW, "eval@bu.example")
    snap = _snap([_course(1, "APPROVED", bu_course="CAS CS 112", decision=decision), _course(2, "MATCHED", bu_course="CAS CS 112"),
                  _course(3, "DENIED")], "READY_TO_POST")
    stage, status, cases, sender = _posting(snap)
    result = stage.run()
    assert (result.cases, result.rows) == (1, 2)
    assert result.summary == "posting list with 2 course(s) of 1 case(s) sent to a@bu.example, b@bu.example"
    assert [s[0].to for s in sender.sent] == ["a@bu.example", "b@bu.example"] and sender.sent[0][1] == "posting_list" and sender.sent[0][2] is None
    att = sender.sent[0][0].attachments[0]
    assert att.file_name == "posting-ready-2026-03-04-1030.csv" and att.content.startswith(b"\xef\xbb\xbfbu_id,student_name")
    csv = result.csv
    assert "U1,Sam Student,BU-TC-2026-0001,Lakeshore,X1,Title 1,Fall 2025,4,CAS CS 112,Data Structures,4.00,T,eval@bu.example,2026-03-04,evaluator decision" in csv
    assert "standing BU decision #42" in csv and "Dr Old" in csv
    assert status.batches == [("a@bu.example,b@bu.example", "mid-1", [("BU-TC-2026-0001", 1), ("BU-TC-2026-0001", 2)])]
    assert cases.statuses == [("BU-TC-2026-0001", "POSTING_SENT")]


def test_posting_not_due_preview_and_nothing_to_post():
    snap = _snap([_course(1, "MATCHED", bu_course="CAS CS 112")], "READY_TO_POST")
    stage, *_ = _posting(snap, batch_at=datetime(2026, 3, 4, 8, 0, tzinfo=timezone.utc))
    assert stage.run() == PostingRunResult(0, 0, "the next posting list is not due yet")
    assert stage.run(preview=True).summary == "preview"
    assert stage.run(force=True).cases == 1

    denied = _snap([_course(1, "DENIED")], "READY_TO_POST")
    stage, status, cases, sender = _posting(denied)
    r = stage.run()
    assert r.summary == "nothing is waiting to be posted; 1 case(s) with nothing to post were closed"
    assert cases.statuses == [("BU-TC-2026-0001", "CLOSED")] and sender.sent[0][1] == "case_closed"


def test_close_posted_closes_and_reports():
    snap = _snap([_course(1, "MATCHED", bu_course="CAS CS 112")], "POSTING_SENT")
    stage, status, cases, sender = _posting(snap)
    result = stage.close_posted("POSTED BU-TC-2026-0001\nposted BU-TC-2026-0002", None)
    assert result == CloseResult("1 case(s) closed (BU-TC-2026-0001); BU-TC-2026-0002: no such case", "closed", ["BU-TC-2026-0001"])
    assert cases.statuses == [("BU-TC-2026-0001", "CLOSED")]
    assert sender.sent[0][0].text_body == "Sam closed 4"
    waiting = _snap([_course(1, "WITH_EVALUATOR")], "WITH_EVALUATOR")
    stage2, *_ = _posting(waiting)
    assert stage2.close_posted("POSTED BU-TC-2026-0001", None).summary == "0 case(s) closed (); BU-TC-2026-0001: not waiting to be posted (status WITH_EVALUATOR)"

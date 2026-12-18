from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal

from transfer_agent.domain.decisions import decision_token
from transfer_agent.domain.rules.program_rules import BuCourse
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusFile
from transfer_agent.data.repositories.case_repository import CaseRecord
from transfer_agent.data.repositories.course_repository import CourseMatchRow, CourseRow
from transfer_agent.data.repositories.document_repository import StoredDocument
from transfer_agent.data.repositories.equivalency_repository import InstitutionInfo
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.data.repositories.match_repository import CourseMatchRecord
from transfer_agent.data.repositories.packet_repository import EvaluatorRow, PacketRecord
from transfer_agent.data.repositories.syllabus_request_repository import ReceivedSyllabus
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions
from transfer_agent.application.packet_stage import IPacketDispatcher, NoPackets, PacketRunResult, PacketStage

from .support_stage_fakes import FakeSender, FakeTemplates, ns

CASE = "BU-TC-2026-0001"
KEY = "0123456789abcdef0123"
DECISION = {
    "assessments": [
        {"bu_course": "CAS CS 112", "coverage": 0.825, "level_check": "same_level", "verified_overlap": [{"student_quote": "loops", "bu_quote": "iteration"}]},
        {"bu_course": "CAS CS 111", "coverage": 0.4, "level_check": "lower_level", "verified_overlap": []},
    ],
    "adjustments": ["capped by program rule"],
}


def _row(cid, no, status="MATCH_PROPOSED"):
    return CourseMatchRow(cid, CASE, 1, no, "INST", f"X{no}", f"Intro {no}", Decimal(3), "eligible", Decimal("3.00"), status, None, None, None, None)


def _course(no):
    return CourseRow(CASE, 1, no, "INST", None, f"X{no}", f"Intro {no}", Decimal(3), Decimal(3), "semester", "A", "completed", "Fall 2025", None, None,
                     "eligible", Decimal("3.00"), "[]", "[]", False)


def _match(cid, kind="Equivalent", bu="CAS CS 112", closest=None, combined=None):
    return CourseMatchRecord(CASE, cid, kind, bu, closest, combined, "High", "summary text", json.dumps(DECISION), None, "ai", None, None, None, None, None, None)


class _Packets:
    def __init__(self, evaluators=True):
        self.evaluators = evaluators
        self.created = []
        self.deleted = []
        self.message_ids = {}

    def get_cases_ready_for_packet(self):
        return [CASE, "OTHER"]

    def get_active_evaluators(self, dept):
        return [EvaluatorRow(dept, "Dr Eval", "eval@bu.example")] if self.evaluators and dept == "CAS CS" else []

    def create(self, case_id, dept, email, name, items):
        self.created.append((case_id, dept, email, name, list(items)))
        return PacketRecord(len(self.created), case_id, dept, email, name, 1, "open")

    def set_message_id(self, pid, mid):
        self.message_ids[pid] = mid

    def delete_unsent(self, pid):
        self.deleted.append(pid)


def _stage(rows, matches, sender=None, evaluators=True):
    packets = _Packets(evaluators)
    courses = ns(statuses={}, get_for_matching=lambda cid: rows, get_by_case=lambda cid: [_course(r.row_no) for r in rows],
                 set_status=lambda i, s: courses.statuses.__setitem__(i, s))
    cases = ns(status=None, find=lambda cid: CaseRecord(CASE, "U1", "READY_FOR_EVALUATOR", "Transfer", "s", None, None),
               set_status=lambda cid, s: setattr(cases, "status", s))
    sender = sender or FakeSender()
    stored = [StoredDocument(5, "syllabus.pdf", "h", "cases/x/syllabus.pdf", None, None)]
    files = ns(read=lambda p: b"FILE:" + p.encode())
    stage = PacketStage(
        courses, ns(get_by_case=lambda cid: matches), ns(get_received=lambda cid: [ReceivedSyllabus(rows[0].course_id, 5, None)] + [
            ReceivedSyllabus(r.course_id, None, "http://syl") for r in rows[1:]]),
        ns(get_stored=lambda cid: stored, get_info_answer_files=lambda cid: []), files,
        ns(get_current_files=lambda codes: [BuSyllabusFile("CAS CS 112", "Fall 2025", "3", "cs112.pdf", b"%PDF")]),
        ns(get_bu_catalog=lambda: [BuCourse("CAS CS 112", "CAS CS", "Core", Decimal(4)), BuCourse("CAS CS 111", "CAS CS", None, None)],
           get_bu_titles=lambda: {"CAS CS 112": "Data Structures", "CAS CS 111": "Intro"}),
        ns(get_by_case=lambda cid: []), packets, ns(find_by_bu_id=lambda bu: SenderIdentity(True, False, "U1", "Sam Student", None, "s@x.com", "NoDept")),
        cases, ns(get_institutions=lambda ids: {i: InstitutionInfo(i, "LAKESHORE COMMUNITY college", True) for i in ids}), FakeTemplates(), sender,
        MailOptions(user="agent@example.com"), DecisionOptions(KEY))
    return stage, packets, courses, cases, sender


def test_noop_dispatcher_and_protocol():
    assert NoPackets().run_for_case("x") == PacketRunResult(0, 0, "evaluator packets are switched off in this run")
    assert isinstance(NoPackets(), IPacketDispatcher)


def test_run_for_case_sends_one_signed_packet_per_evaluator():
    rows = [_row(10, 1), _row(11, 2)]
    stage, packets, courses, cases, sender = _stage(rows, [_match(10), _match(11, "Elective", None, "CAS CS 111")])
    result = stage.run_for_case(CASE)
    assert result == PacketRunResult(1, 2, "1 packet(s) sent covering 2 course(s)")
    assert packets.created == [(CASE, "CAS CS", "eval@bu.example", "Dr Eval", [(1, 10), (2, 11)])]
    assert packets.message_ids == {1: "mid-1"}
    assert courses.statuses == {10: "WITH_EVALUATOR", 11: "WITH_EVALUATOR"} and cases.status == "WITH_EVALUATOR"
    message, kind, case_id = sender.sent[0]
    assert kind == "evaluator_packet" and case_id == CASE and message.to == "eval@bu.example"
    token = decision_token.create(KEY.encode(), CASE, 1, 1, "eval@bu.example")
    assert message.subject == f"[{CASE}] [{token}] CAS CS (2)"
    assert decision_token.verify(KEY.encode(), token, CASE, "eval@bu.example") == decision_token.TokenCheck.Valid
    lines = message.text_body.splitlines()
    assert "C1 X1 EQUIVALENT to CAS CS 112 | C1: APPROVE CAS CS 112 | 3 semester credits = 3.00 BU credits" in lines
    assert "C2 X2 ELECTIVE (closest BU course: CAS CS 111) | C2: ELECTIVE 3 | 3 semester credits = 3.00 BU credits" in lines
    # attachments: the student's syllabus once, the compared BU syllabus once
    assert [(a.file_name, a.content) for a in message.attachments] == [("syllabus.pdf", b"FILE:cases/x/syllabus.pdf"), ("cs112.pdf", b"%PDF")]


def test_unsent_packet_is_withdrawn_and_courses_stay():
    rows = [_row(10, 1)]
    stage, packets, courses, cases, sender = _stage(rows, [_match(10)], FakeSender(block=True))
    result = stage.run_for_case(CASE)
    assert result == PacketRunResult(0, 0, "0 packet(s) sent covering 0 course(s); packet to eval@bu.example NOT sent (blocked for the test)")
    assert packets.deleted == [1] and courses.statuses == {} and cases.status is None


def test_department_without_evaluator_waits():
    rows = [_row(10, 1)]
    stage, packets, *_ = _stage(rows, [_match(10)], evaluators=False)
    assert stage.run_for_case(CASE).summary == '0 packet(s) sent covering 0 course(s); no active evaluator for "CAS CS" (X1)'
    assert packets.created == []


def test_nothing_to_send_when_no_course_is_proposed():
    stage, *_ = _stage([_row(10, 1, "WITH_EVALUATOR")], [_match(10)])
    assert stage.run_for_case(CASE) == PacketRunResult(0, 0, "no course is waiting for an evaluator")


def test_run_pending_honours_only_cases():
    stage, *_ = _stage([_row(10, 1)], [_match(10)])
    assert stage.run_pending(["nope"]) == "nothing waiting to be sent to an evaluator"
    out = stage.run_pending([CASE])
    assert out == f"{CASE}: 1 packet(s) sent covering 1 course(s)"


def test_preview_uses_a_placeholder_token_and_includes_with_evaluator_courses():
    stage, packets, courses, cases, sender = _stage([_row(10, 1, "WITH_EVALUATOR")], [_match(10)])
    messages = stage.preview(CASE)
    assert len(messages) == 1 and "DEC-preview.0.0000000000000000" in messages[0].subject
    assert packets.created == [] and sender.sent == []

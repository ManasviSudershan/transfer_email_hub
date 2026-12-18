from __future__ import annotations

from decimal import Decimal

from transfer_agent.domain.rules.program_rules import BuCourse
from transfer_agent.data.repositories.case_repository import CaseRecord
from transfer_agent.data.repositories.course_repository import CourseMatchRow
from transfer_agent.data.repositories.decision_repository import DecisionRecord
from transfer_agent.data.repositories.packet_repository import PacketItem, PacketRecord
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.application.decision_capture import DecisionCapture, _reply_subject

from .support_stage_fakes import FakeSender, FakeTemplates, make_message, ns


def _packet(status="open"):
    return PacketRecord(1, "BU-TC-2026-0001", "CAS CS", "eval@bu.example", "Dr Eval", 1, status)


class _Packets:
    def __init__(self, status="open"):
        self.packet = _packet(status)

    def get(self, packet_id):
        return self.packet

    def get_items(self, packet_id):
        return [PacketItem(1, 1, 10), PacketItem(1, 2, 11)]


class _Decisions:
    def __init__(self):
        self.rows: list[DecisionRecord] = []
        self.decided = False

    def save_proposed(self, packet_id, decisions, source, message_id):
        self.source = source
        for course_id, item_no, action, bu, credits, text in decisions:
            self.rows = [r for r in self.rows if not (r.item_no == item_no and r.status == "proposed")]
            self.rows.append(DecisionRecord(len(self.rows) + 1, packet_id, course_id, item_no, action, bu, credits, text, source, "proposed"))

    def get(self, packet_id, status):
        return [r for r in self.rows if r.status == status]

    def confirm(self, packet_id):
        self.rows = [DecisionRecord(r.decision_id, r.packet_id, r.course_id, r.item_no, r.action, r.bu_course, r.credits, r.text, r.source,
                                    "confirmed" if r.status == "proposed" else r.status) for r in self.rows]

    def mark_packet_decided(self, packet_id):
        self.decided = True


class _Courses:
    def __init__(self):
        def row(cid, no, code):
            return CourseMatchRow(cid, "BU-TC-2026-0001", 1, no, "INST", code, "Title " + code, Decimal(4), "eligible", Decimal(4), "WITH_EVALUATOR", None, None, None, None)
        self.rows = {10: row(10, 1, "CS 101"), 11: row(11, 2, "MA 101")}
        self.matched: list = []

    def get_for_matching(self, case_id):
        return list(self.rows.values())

    def set_match(self, course_id, status, bu_course, source, official_id, detail, flags):
        self.matched.append((course_id, status, bu_course, source))
        r = self.rows[course_id]
        self.rows[course_id] = CourseMatchRow(*(r.course_id, r.case_id, r.doc_id, r.row_no, r.institution_id, r.code, r.title, r.credits_raw, r.rule_outcome,
                                                r.credits_bu, status, bu_course, source, r.match_detail_json, r.program_flags_json))

    def set_status(self, course_id, status):
        r = self.rows[course_id]
        self.rows[course_id] = CourseMatchRow(*(r.course_id, r.case_id, r.doc_id, r.row_no, r.institution_id, r.code, r.title, r.credits_raw, r.rule_outcome,
                                                r.credits_bu, status, r.bu_course, r.match_source, r.match_detail_json, r.program_flags_json))


class _Cases:
    def __init__(self):
        self.status = None

    def find(self, case_id):
        return CaseRecord(case_id, "U1", "DECISION", "Transfer credit", "stu-mid", None, "rcpt-mid")

    def set_status(self, case_id, status):
        self.status = status


def _build(packet_status="open"):
    packets, decisions, courses, cases, sender = _Packets(packet_status), _Decisions(), _Courses(), _Cases(), FakeSender()
    added = []
    equiv = ns(add_approved=lambda *a: added.append(a) or True)
    identities = ns(find_by_bu_id=lambda bu: ns(email="stu@example.com", name="Sam Student"))
    catalog = ns(get_bu_catalog=lambda: [BuCourse("CAS CS 112", "CAS CS", "Core", Decimal(4)), BuCourse("CAS CS 999", "CAS CS", "BU only", Decimal(4))])
    rules = ns(get_all=lambda: [ns(key="program.group_c.marker", value="BU only")])
    documents = ns(get_stored=lambda case_id: [])
    requests = ns(get_received=lambda case_id: [])
    capture = DecisionCapture(packets, decisions, courses, cases, identities, catalog, rules, equiv, documents, requests, FakeTemplates(), sender,
                              None, None, None, MailOptions(user="agent@example.com"))
    return capture, decisions, courses, cases, sender, added


def test_reply_subject_strips_re_and_newlines():
    assert _reply_subject("RE: re:  Hello\r\nworld") == "Re: Hello world"


def test_decision_lines_are_saved_as_proposed_and_read_back():
    capture, decisions, courses, cases, sender, _ = _build()
    result = capture.handle(make_message(body="C1: APPROVE CAS CS 112\nC2: APPROVE CAS CS 999\nC9: DENY reason: x"))
    assert result.folder_key == "evaluator_replies"
    assert result.outcome == "1 decision(s) read (lines), 2 line(s) not usable; read-back sent"
    assert [(r.item_no, r.action, r.bu_course) for r in decisions.get(1, "proposed")] == [(1, "Approve", "CAS CS 112")]
    message, kind, case_id = sender.sent[0]
    assert kind == "decision_confirm" and case_id == "BU-TC-2026-0001"
    assert "C1: APPROVE CAS CS 112 (4 BU credits)" in message.text_body
    assert "WAIT C2: MA 101 Title MA 101" in message.text_body
    assert "confirm=mailto:agent@example.com?subject=" in message.text_body
    assert message.in_reply_to == "m1" and message.subject.startswith("Re: [BU-TC-2026-0001]")


def test_unreadable_reply_gets_an_error_line():
    capture, _, _, _, sender, _ = _build()
    result = capture.handle(make_message(body="thanks, will do"))
    assert result.outcome == "0 decision(s) read (lines), 1 line(s) not usable; read-back sent"
    assert 'ERR We could not find a decision in your reply.' in sender.sent[0][0].text_body


def test_reply_to_a_decided_packet_changes_nothing():
    capture, decisions, _, _, sender, _ = _build("decided")
    result = capture.handle(make_message(body="C1: APPROVE CAS CS 112"))
    assert result.outcome == "reply to a packet that is decided: nothing changed; evaluator told"
    assert result.folder_key == "evaluator_replies"
    assert decisions.rows == [] and sender.sent[0][1] == "decision_notice"
    assert "already confirmed" in sender.sent[0][0].text_body


def test_reply_to_a_superseded_packet_uses_the_replaced_wording():
    capture, _, _, _, sender, _ = _build("superseded")
    capture.handle(make_message(body="CONFIRM"))
    assert "replaced by a newer one" in sender.sent[0][0].text_body


def test_confirm_applies_decisions_and_readies_the_case_for_posting():
    capture, decisions, courses, cases, sender, added = _build()
    capture.handle(make_message(body="C1: APPROVE CAS CS 112\nC2: DENY reason: too old"))
    result = capture.handle(make_message(body="CONFIRM", message_id="m2"))
    assert result.outcome == "2 decision(s) confirmed and applied; case READY_TO_POST; recorded note sent"
    assert result.folder_key == "ready_to_post" and cases.status == "READY_TO_POST"
    assert courses.matched == [(10, "APPROVED", "CAS CS 112", "evaluator")]
    assert courses.rows[11].status == "DENIED"
    assert decisions.decided is True
    assert added[0][0] == "INST" and added[0][1] == "CS 101" and added[0][5] == "CAS CS 112" and added[0][7] == "eval@bu.example"
    last = sender.sent[-1]
    assert last[1] == "decision_recorded"
    assert "NOTE Every course of this student is now decided." in last[0].text_body
    assert "NOTE CS 101 is now a standing BU decision" in last[0].text_body


def test_confirm_with_nothing_proposed():
    capture, _, _, _, sender, _ = _build()
    result = capture.handle(make_message(body="confirm"))
    assert result.outcome == "CONFIRM with nothing to confirm; read-back sent"
    assert "ERR There is nothing waiting for confirmation." in sender.sent[0][0].text_body


def test_info_question_goes_to_the_student_and_case_awaits_student():
    capture, _, courses, cases, sender, _ = _build()
    capture.handle(make_message(body="C1: INFO what is the lab hours?\nC2: ELECTIVE 3"))
    result = capture.handle(make_message(body="CONFIRM", message_id="m2"))
    assert result.outcome.startswith("2 decision(s) confirmed and applied; case AWAITING_STUDENT")
    assert result.folder_key == "decision_received"
    assert courses.rows[10].status == "INFO_REQUESTED" and courses.rows[11].status == "ELECTIVE"
    question = next(s for s in sender.sent if s[1] == "student_question")
    assert question[0].to == "stu@example.com" and question[0].in_reply_to == "rcpt-mid"
    assert "Sam: CS 101 Title CS 101 what is the lab hours?" in question[0].text_body

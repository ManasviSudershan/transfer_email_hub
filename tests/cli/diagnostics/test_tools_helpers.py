"""Unit tests of the pure parts of the CLI tools (cli/diagnostics): the output formats, the stand-ins and the case listing. The tools themselves need the
database, the model and the mailbox and are not run here."""
from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from transfer_agent.domain.matching import match_validator
from transfer_agent.domain.matching.match_models import BuCandidate, MatchInput, MatchKind, MatchSettings
from transfer_agent.data.repositories.email_template_repository import EmailTemplate, EmailTemplateRepository
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.cli.diagnostics import _common, _standins, _wiring
from transfer_agent.cli.diagnostics.case_tools import CaseTools
from transfer_agent.cli.diagnostics.email_preview import FolderTemplates, packet, samples
from transfer_agent.cli.diagnostics.loop_guard_test import CountingGateway


def test_formats_match_the_dotnet_composites():
    assert _common.up_to_two(Decimal("4")) == "4" and _common.up_to_two(Decimal("2.66")) == "2.66" and _common.up_to_two(Decimal("2.50")) == "2.5"
    assert _common.fixed(Decimal("2.665"), 2) == "2.67" and _common.fixed(Decimal("4"), 2) == "4.00"
    assert _common.percent0(Decimal("0.8")) == "80%" and _common.percent0(Decimal("0.605")) == "61%"
    assert _common.ljust("ab", 4) == "ab  " and _common.ljust(None, 3) == "   " and _common.rjust(5, 3) == "  5"
    assert _common.norm_words("  Jordan   A.\tLee ") == "jordan a. lee"


def test_checker_counts_failures_and_prints(capsys):
    c = _common.Checker()
    assert c.check(True, "fine") and not c.check(False, "broken", "why")
    out = capsys.readouterr().out
    assert "PASS  fine" in out and "FAIL  broken  [why]" in out
    assert c.failures == 1 and c.passes == 1 and not c.ok


def test_enum_is_ignores_case_and_underscores():
    from transfer_agent.application.message_processor import ProcessStatus
    assert _common.enum_is(ProcessStatus.AlreadyProcessed, "already_processed") and _common.enum_is("PROCESSED", "Processed")
    assert not _common.enum_is(ProcessStatus.Processed, "NotBuiltYet")


def test_quote_and_wrong_case_helpers():
    text = "Intro\nWe cover Linked Lists and stacks in week three, then trees."
    assert _standins.quote(text, "linked lists", 4) == "Linked Lists and stacks"
    assert _standins.quote(text, "no such text", 3) == "no such text"
    assert _standins.mc_wrong_case("BU-TC-2026-0001") == "BU-TC-2026-0009" and _standins.mc_wrong_case("BU-TC-2026-0009") == "BU-TC-2026-0008"
    assert _standins.mc_wrong_case("AB") == "AB9"


def test_recording_gateway_records_and_refuses_reading():
    g = _standins.RecordingGateway()
    mid = g.send(OutboundMessage("a@test.invalid", "s", "b"))
    g.copy("INBOX", 1, "X"); g.move("INBOX", 1, "Y"); g.ensure_folders(["F1", "F2"])
    assert mid == "recorded-1@test.invalid" and len(g.sent) == 1 and g.copies == [("INBOX", 1, "X")] and g.moves == [("INBOX", 1, "Y")] and g.ensured == ["F1", "F2"]
    with pytest.raises(NotImplementedError):
        g.list_messages("INBOX")


def test_counting_gateway_counts_sends_only():
    g = CountingGateway()
    assert g.send(OutboundMessage("a@test.invalid", "s", "b")) == "stub-1@test.invalid" and g.sent == 1
    with pytest.raises(NotImplementedError):
        g.get_message("INBOX", 1)


def test_no_model_matcher_fails_loudly():
    m = _standins.NoModelMatcher()
    with pytest.raises(RuntimeError):
        m.compare(None)
    assert m.calls == 1


def test_late_dispatcher_waits_for_the_real_stage():
    d = _standins.LateDispatcher()
    assert d.run_for_case("BU-TC-2026-0001").packets == 0
    d.inner = SimpleNamespace(run_for_case=lambda cid: SimpleNamespace(packets=1, courses=1, summary=cid))
    assert d.run_for_case("X").summary == "X"


def test_canned_interpreter_reads_the_magic_phrase():
    i = _standins.CannedInterpreter()
    assert i.interpret("Looks fine to me", []).lines[0].argument == "CAS CS 112" and list(i.interpret("hmm", []).lines) == []


_BU = ("CS 112 Introduction to Computer Science 2. Topics: linked lists and stacks, Trees and traversal, Tables and hashing, recursion, graph search. "
       "Assessment by programming assignments.")
_STUDENT = ("CIS 210 Data Structures. We study linked lists and stacks, binary search trees and heaps, hash tables and graphs. Assessment: projects and exams. "
            "Learning outcomes include analysing running time.")


def _input(student_code: str = "CIS 210") -> MatchInput:
    cand = BuCandidate("CAS CS 112", "Introduction to Computer Science 2", Decimal(4), 90.0, ["data"], False, "digest", _BU)
    return MatchInput(_STUDENT, student_code, "Data Structures", Decimal(4), [cand], False)


def test_canned_matcher_good_answer_passes_the_real_validator():
    canned = _standins.CannedMatcher(_STUDENT)
    inp = _input()
    result = canned.compare(inp)
    assert canned.calls == 1 and result.usage.model == "canned" and "CAS CS 112" in result.raw
    json.loads(result.raw)
    decision = match_validator.validate(result.match, inp, MatchSettings())
    assert decision.kind == MatchKind.Equivalent and decision.bu_course == "CAS CS 112"
    assert any(len(a.verified_overlap) >= 2 for a in decision.assessments)


def test_canned_matcher_bad_answer_is_not_accepted():
    canned = _standins.CannedMatcher(_STUDENT)
    canned.mode = "bad"
    inp = _input()
    decision = match_validator.validate(canned.compare(inp).match, inp, MatchSettings())
    assert decision.kind != MatchKind.Equivalent and decision.bu_course != "CAS CS 320"


def test_canned_matcher_down_and_elective_for_cs12():
    canned = _standins.CannedMatcher()
    canned.mode = "down"
    with pytest.raises(ConnectionError):
        canned.compare(_input())
    canned.mode = "good"
    assert canned.compare(_input("CS 12")).match.recommendation == "elective"


def test_fake_analyzer_picks_the_document_by_file_name():
    a = _standins.FakeAnalyzer()
    a.name = "Jordan A. Lee"
    a.lakeshore_id = "L"
    a.harbor_id = "H"
    assert a.analyze(b"", "Harbor_case.pdf", "x").transcript.institution == "Harbor College"
    assert [c.code for c in a.analyze(b"", "lakeshore_case.pdf", "x").transcript.courses] == ["MATH 151", "ECON 201", "PSYC 101", "CIS 210"]
    assert a.analyze(b"", "lakeshore_groupc.pdf", "x").transcript.courses[0].code == "CIS 350"
    assert a.analyze(b"", "x.docx", "x").kind.name == "Unsupported" and a.analyze(b"", "my_scan.pdf", "x").kind.name == "Scanned"
    assert a.analyze(b"", "syllabus_a.pdf", "x").transcript.document_type == "syllabus"
    assert a.analyze(b"", "someone_else.pdf", "x").transcript.student_name == "Riley M. Parker"
    assert a.analyze(b"", "t.pdf", "x").transcript.student_name == "Jordan A. Lee"
    with pytest.raises(ConnectionError):
        a.analyze(b"", "boom.pdf", "x")
    a.down = False
    assert a.analyze(b"", "boom.pdf", "x").transcript is not None


def test_wiring_builds_the_graph_without_a_database():
    w = _wiring.build(object(), _standins.RecordingGateway(), analyzer=_standins.FakeAnalyzer(), matcher=_standins.NoModelMatcher(),
                      interpreter=_standins.CannedInterpreter(), storage_root="unused", decision_key="k" * 32, mail_user="x@test.invalid")
    assert type(w.processor).__name__ == "MessageProcessor" and type(w.make_packet_stage()).__name__ == "PacketStage"
    assert w.make_matching_stage(_standins.CannedMatcher()) is not w.matching_stage


class _Fake:
    def __init__(self, **kw): self.__dict__.update(kw)


def test_case_tools_describe_lists_documents_courses_and_the_recommendation():
    the_case = _Fake(case_id="BU-TC-2026-0001", status="PARSED", bu_id="UTEST1", thread_subject="[BU-TC-2026-0001] Transfer credit evaluation")
    docs = [_Fake(file_name="a.pdf", content_status="verified", content_reason=None), _Fake(file_name="b.pdf", content_status=None, content_reason="why")]
    row = _Fake(code="CIS 210", calendar="semester", credits_raw=Decimal("4.00"), grade="B", term="Fall 2025", rule_outcome="eligible", credits_bu=Decimal(4),
                evaluator_confirms=True, rule_reasons_json=json.dumps(["one-year deadline"]), doc_id=7, row_no=1)
    match_row = _Fake(doc_id=7, row_no=1, status="MATCH_PROPOSED", bu_course="CAS CS 112", course_id=99)
    decision = {"adjustments": ["quote dropped"], "assessments": [{"bu_course": "CAS CS 112", "coverage": 0.8, "level_check": "same",
                                                                    "verified_overlap": [{"student_quote": "linked lists", "bu_quote": "linked lists"}]}]}
    rec = _Fake(course_id=99, kind="Equivalent", bu_course="CAS CS 112", confidence="High", source="ai", closest_course=None, summary="Same topics", decision_json=json.dumps(decision))
    tools = CaseTools(_Fake(find=lambda cid: the_case if cid == the_case.case_id else None), None, _Fake(get_stored=lambda cid: docs),
                      _Fake(get_by_case=lambda cid: [row], get_for_matching=lambda cid: [match_row]), None, None, _Fake(get_by_case=lambda cid: [rec]))
    text = tools.describe("BU-TC-2026-0001")
    assert text.splitlines()[0] == 'BU-TC-2026-0001  status PARSED  student UTEST1  subject "[BU-TC-2026-0001] Transfer credit evaluation"'
    assert "  a.pdf  [verified]" in text and "  b.pdf  [not checked yet]  why" in text
    assert "CIS 210    semester      4 cr  B   Fall 2025" in text and "BU credits  4.00  MATCH_PROPOSED = CAS CS 112  (evaluator confirms)" in text
    assert "        - one-year deadline" in text
    assert "=> recommendation: Equivalent CAS CS 112  (High confidence, ai)" in text and "! quote dropped" in text
    assert "CAS CS 112: 80% covered, 1 verified overlap(s), level same" in text and '"linked lists"  ~  "linked lists"' in text
    assert tools.describe("nope") == "No case nope."


def test_case_tools_retry_messages():
    tools = CaseTools(_Fake(find=lambda cid: None), None, None, None, None, None)
    assert tools.retry("X") == "No case X."
    the_case = _Fake(case_id="C", status="PARSED", bu_id="B")
    t2 = CaseTools(_Fake(find=lambda cid: the_case), _Fake(find_by_bu_id=lambda b: None), None, None, None, None)
    assert t2.retry("C") == "The student of C is not in the roster."
    t3 = CaseTools(_Fake(find=lambda cid: the_case), _Fake(find_by_bu_id=lambda b: _Fake(name="N", email="e", start_term="T", program="P")),
                   _Fake(get_pending_review=lambda cid: []), None, None, None)
    assert t3.retry("C") == "C: no document is waiting for a check."


def test_folder_templates_prefer_files_over_the_database(tmp_path, monkeypatch):
    base = EmailTemplate("receipt", "subj", "text", "<p>html</p>")
    monkeypatch.setattr(EmailTemplateRepository, "get", lambda self, key: base)
    (tmp_path / "receipt.html").write_text("<b>file</b>", encoding="utf-8")
    ft = FolderTemplates(object(), tmp_path)
    t = ft.get("receipt")
    assert t.html_template == "<b>file</b>" and t.text_template == "text" and t.subject_template == "subj"


def test_samples_writes_every_preview_file(tmp_path):
    class Templates:
        def get(self, key):
            return EmailTemplate(key, "Subject of " + key, "Hello", "<p>Hello</p>")

    assert samples(Templates(), tmp_path) == 0
    names = {p.name for p in tmp_path.iterdir()}
    for stem in ("readback", "recorded", "reminder", "receipt", "syllabus-request", "syllabus-received-partial", "syllabus-received-complete", "status-update"):
        assert f"{stem}.html" in names and f"{stem}.txt" in names


def test_packet_preview_writes_files_and_reports_unknown_cases(tmp_path, capsys):
    from transfer_agent.mail.mail_models import MailAttachment
    msg = OutboundMessage("ev@test.invalid", "Subj", "text", "<p>h</p>", attachments=[MailAttachment("a.pdf", "application/pdf", b"x")])
    assert packet(SimpleNamespace(preview=lambda cid: [msg]), "BU-TC-2026-0001", tmp_path) == 0
    assert (tmp_path / "BU-TC-2026-0001-packet-1.txt").read_text(encoding="utf-8").startswith("To: ev@test.invalid\nSubject: Subj\nAttachments: a.pdf\n\ntext")
    assert packet(SimpleNamespace(preview=lambda cid: []), "X", tmp_path) == 1
    assert "no course with a recommendation" in capsys.readouterr().out

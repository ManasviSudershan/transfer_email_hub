import logging
from types import SimpleNamespace

import pytest

from transfer_agent.domain.clock import FixedClock
from transfer_agent.domain.routing import router as router_module
from transfer_agent.domain.routing.router import RouteAction, RouteDecision
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.application import message_processor as mp
from transfer_agent.application.document_reviewer import ReviewOutcome
from transfer_agent.application.facts_builder import DbCaseDirectory, FactsBuilder
from transfer_agent.application.message_processor import MessageProcessor, ProcessStatus
from transfer_agent.application.syllabus_intake import SyllabusIntakeResult

from .fakes import (
    FakeCases, FakeDocuments, FakeFiles, FakeFolders, FakeIdentities, FakeMail, FakeProcessed, FakeSender, FakeTemplates, message, pdf,
)

STUDENT = SenderIdentity(True, False, "U1", "Ada Lovelace", "Fall 2025", "student@example.edu", "CS")
EVALUATOR = SenderIdentity(False, True)
CLOCK = FixedClock(__import__("datetime").datetime(2026, 3, 5, 12, 0))


class Verifier:
    def __init__(self, ok=True):
        self.ok = ok

    def verify(self, token, sender_email):
        return self.ok


class Staff:
    def __init__(self, *addresses):
        self.addresses = set(addresses)

    def is_staff(self, email):
        return email in self.addresses


class Reviewer:
    def __init__(self, outcome=None, error=None):
        self.outcome = outcome or ReviewOutcome("intake", "PARSED", "1 document(s) verified", False, False, 3)
        self.error = error
        self.calls = []

    def review(self, record, student, docs, replacement=False):
        self.calls.append((record, student, list(docs), replacement))
        if self.error:
            raise self.error
        return self.outcome


class Intake:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def receive(self, record, first_name, reply, docs, skipped):
        self.calls.append((record, first_name, reply, list(docs), list(skipped)))
        return self.result


class Matching:
    def __init__(self, error=None):
        self.error = error
        self.cases = []

    def run_for_case(self, case_id):
        self.cases.append(case_id)
        if self.error:
            raise self.error
        return SimpleNamespace(summary="1 recommendation(s) made")


class Packets:
    def __init__(self):
        self.cases = []

    def run_for_case(self, case_id):
        self.cases.append(case_id)
        return SimpleNamespace(summary="1 packet(s) sent")


class Capture:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    def handle(self, m):
        if self.error:
            raise self.error
        return self.result


class InfoAnswers:
    def __init__(self, waiting=False):
        self._waiting = waiting
        self.received = []

    def waiting(self, case_id):
        return self._waiting

    def receive(self, record, first_name, m, docs):
        self.received.append((record.case_id, first_name, list(docs)))
        return SimpleNamespace(summary="answer passed to the evaluator", folder_key="with_evaluator")


class Notifier:
    def __init__(self):
        self.calls = []

    def send(self, case_id, reason, force=False):
        self.calls.append((case_id, reason, force))
        return SimpleNamespace(sent=True, summary="status update sent")


class Posting:
    def __init__(self, error=None):
        self.error = error

    def close_posted(self, body, subject):
        if self.error:
            raise self.error
        return SimpleNamespace(summary="closed BU-TC-2026-0001", folder_key="closed", closed=["BU-TC-2026-0001"])


def build(identity=STUDENT, sender=None, reviewer=None, intake=None, matching=None, info=None, posting=None, capture=None, verifier=None, staff=None,
          cases=None, email="student@example.edu"):
    cases = cases or FakeCases()
    mail, processed, documents, files = FakeMail(), FakeProcessed(), FakeDocuments(), FakeFiles()
    sender = sender or FakeSender()
    identities = FakeIdentities({email: identity} if identity else {})
    facts = FactsBuilder(identities, DbCaseDirectory(cases), MailOptions(user="agent@example.edu"), verifier, staff)
    packets, notifier = Packets(), Notifier()
    mproc = MessageProcessor(
        mail, facts, processed, FakeFolders(), cases, identities, FakeTemplates(), documents, files, sender, reviewer or Reviewer(),
        intake, matching or Matching(), packets, capture, info or InfoAnswers(), notifier, posting or Posting(), CLOCK)
    return SimpleNamespace(p=mproc, mail=mail, processed=processed, documents=documents, files=files, sender=sender, cases=cases, packets=packets,
                           notifier=notifier, matching=matching, reviewer=reviewer)


def test_auto_reply_is_ignored_and_filed_in_quarantine():
    t = build()
    r = t.p.process(message(headers={"Authentication-Results": "spf=pass", "Auto-Submitted": "auto-replied"}))
    assert r.status == ProcessStatus.Processed
    assert r.detail == "ignored"
    assert r.decision.rule == "R1"
    assert t.mail.moves == [("INBOX", 7, "BU-Transfer/quarantine")]
    assert t.mail.copies == []
    assert t.processed.completed == [("msg-1", "BU-Transfer/quarantine", "ignored", None)]


def test_own_message_goes_to_the_outbound_log_folder():
    t = build(identity=None, email="agent@example.edu")
    t.p.process(message(from_address="agent@example.edu"))
    assert t.mail.moves[0][2] == "BU-Transfer/outbound_log"


def test_second_claim_is_already_processed_and_touches_nothing():
    t = build()
    t.p.process(message(headers={"Authentication-Results": "spf=pass", "Auto-Submitted": "yes"}))
    again = t.p.process(message(headers={"Authentication-Results": "spf=pass", "Auto-Submitted": "yes"}))
    assert again.status == ProcessStatus.AlreadyProcessed
    assert again.detail == "already claimed or processed"
    assert len(t.mail.moves) == 1


def test_new_institution_agent_not_built_leaves_message_alone(monkeypatch):
    t = build()
    monkeypatch.setattr(router_module, "route_inbound", lambda f: RouteDecision("R5b", "new_institution", RouteAction.NewInstitution, "x"))
    r = t.p.process(message())
    assert r.status == ProcessStatus.NotBuiltYet
    assert r.detail == "R5b NewInstitution: agent not built yet"
    assert t.processed.claimed == set() and t.mail.moves == []


def test_unknown_sender_gets_use_your_registered_email():
    t = build(identity=None)
    r = t.p.process(message(subject="RE: re: Please help\r\nsecond line", from_address="x@example.edu", attachments=[pdf()]))
    assert r.decision.rule == "R7"
    assert r.detail == "told the sender to use the registered email"
    out, kind, case_id = t.sender.messages[0]
    assert kind == "unknown_sender" and case_id is None
    assert out.to == "x@example.edu"
    assert out.subject == "Re: Please help second line"
    assert out.in_reply_to == "msg-1" and list(out.references) == ["ref-1", "msg-1"]
    assert t.mail.moves[0][2] == "BU-Transfer/needs_info"


def test_blocked_reply_is_reported_in_the_outcome():
    t = build(identity=None, sender=FakeSender(sent=False))
    r = t.p.process(message(attachments=[pdf()], from_address="x@example.edu"))
    assert r.detail == "reply NOT sent (rate limit)"


def test_no_attachment_asks_for_a_readable_transcript():
    t = build()
    r = t.p.process(message())
    assert r.decision.rule == "R6"
    assert r.detail == "asked the sender for a readable transcript"
    assert t.sender.kinds == ["needs_info"]
    assert "Need a transcript (no_attachment)." == t.sender.messages[0][0].text_body


def test_unreadable_attachment_reason_is_unreadable():
    t = build()
    t.p.process(message(attachments=[pdf("notes.txt")]))
    assert "(unreadable)" in t.sender.messages[0][0].text_body


def test_unsafe_attachment_from_a_known_student_is_quarantined_with_an_explanation():
    t = build()
    r = t.p.process(message(attachments=[pdf("invoice.pdf.exe", b"MZ")]))
    assert r.decision.rule == "R2"
    assert r.detail == "quarantined; staff alert logged; told the student which file was refused"
    assert t.mail.moves[0][2] == "BU-Transfer/quarantine"
    # evidence only: hash and reason, never the file
    assert t.files.saved == []
    rec = t.documents.recorded[0]
    assert rec.status == "rejected" and rec.case_id is None and rec.reject_reason == "a program, script or macro-enabled file"
    assert "invoice.pdf.exe" in t.sender.messages[0][0].text_body


def test_failed_authentication_is_quarantined_without_any_reply():
    t = build()
    r = t.p.process(message(headers={}, attachments=[pdf()]))
    assert r.detail == "quarantined; staff alert logged"
    assert t.sender.messages == []
    assert t.documents.recorded[0].reject_reason == "sender failed SPF/DKIM/DMARC or Authentication-Results is missing"


def test_decision_tag_from_a_non_evaluator_is_quarantined():
    t = build(verifier=Verifier(True))
    r = t.p.process(message(subject="[DEC-1.1.abcdef0123456789] re"))
    assert r.decision.rule == "R3b"
    assert r.detail == "quarantined; staff alert logged"


def test_unknown_case_tag_goes_to_human_review():
    t = build()
    r = t.p.process(message(subject="[BU-TC-2026-0099] hi"))
    assert r.decision.rule == "R10"
    assert r.detail == "sent to human review"
    assert t.mail.moves[0][2] == "BU-Transfer/human_review"
    assert r.case_id is None


def test_capture_decision_failure_never_loses_the_reply(caplog):
    t = build(identity=EVALUATOR, verifier=Verifier(True), capture=Capture(error=RuntimeError("boom")))
    with caplog.at_level(logging.WARNING):
        r = t.p.process(message(subject="[DEC-1.1.abcdef0123456789] re"))
    assert r.decision.rule == "R3"
    assert r.detail == "evaluator reply could not be processed (RuntimeError); sent to human review"
    assert t.mail.moves[0][2] == "BU-Transfer/human_review"
    assert "Reading the evaluator reply" in caplog.text


def test_capture_decision_success_files_with_the_case():
    cap = Capture(result=SimpleNamespace(case_id="BU-TC-2026-0001", outcome="decisions proposed", folder_key="evaluator_replies"))
    t = build(identity=EVALUATOR, verifier=Verifier(True), capture=cap)
    r = t.p.process(message(subject="[DEC-1.1.abcdef0123456789] re"))
    assert (r.case_id, r.detail) == ("BU-TC-2026-0001", "decisions proposed")
    assert t.mail.ensured == [["BU-Transfer/Cases/BU-TC-2026-0001"]]
    assert t.mail.copies == [("INBOX", 7, "BU-Transfer/Cases/BU-TC-2026-0001")]
    assert t.mail.moves == [("INBOX", 7, "BU-Transfer/evaluator_replies")]
    assert t.processed.completed[0][3] == "BU-TC-2026-0001"


def test_posted_from_staff_closes_cases():
    t = build(staff=Staff("student@example.edu"))
    r = t.p.process(message(subject="POSTED BU-TC-2026-0001", body="POSTED BU-TC-2026-0001"))
    assert r.decision.rule == "R11"
    assert r.detail == "closed BU-TC-2026-0001"
    assert t.mail.moves[0][2] == "BU-Transfer/closed"


def test_posted_failure_goes_to_human_review():
    t = build(staff=Staff("student@example.edu"), posting=Posting(error=ValueError("bad")))
    r = t.p.process(message(body="POSTED BU-TC-2026-0001"))
    assert r.detail == "POSTED reply could not be processed (ValueError); sent to human review"
    assert t.mail.moves[0][2] == "BU-Transfer/human_review"


def test_posted_from_anyone_else_is_quarantined():
    t = build(staff=Staff("someone@else.edu"))
    r = t.p.process(message(body="POSTED BU-TC-2026-0001"))
    assert r.decision.rule == "R11b" and r.detail == "quarantined; staff alert logged"


def test_question_about_own_case_is_answered_with_the_status_update():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "WITH_EVALUATOR", owner="student@example.edu")
    t = build(cases=cases)
    r = t.p.process(message(subject="[BU-TC-2026-0001] where is my case?"))
    assert r.decision.rule == "R9"
    assert r.detail == "question answered with the status update; status update sent"
    assert t.notifier.calls == [("BU-TC-2026-0001", "question", True)]
    assert r.case_id == "BU-TC-2026-0001"
    assert t.mail.moves[0][2] == "BU-Transfer/with_evaluator"
    assert t.mail.copies[0][2] == "BU-Transfer/Cases/BU-TC-2026-0001"


def test_question_is_the_answer_when_an_evaluator_is_waiting():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "WITH_EVALUATOR", owner="student@example.edu")
    info = InfoAnswers(waiting=True)
    t = build(cases=cases, info=info)
    r = t.p.process(message(subject="[BU-TC-2026-0001] here is the answer"))
    assert r.detail == "answer passed to the evaluator"
    assert info.received == [("BU-TC-2026-0001", "Ada", [])]
    assert t.notifier.calls == []
    assert t.mail.moves[0][2] == "BU-Transfer/with_evaluator"


def test_new_submission_happy_path():
    reviewer = Reviewer(ReviewOutcome("awaiting_syllabus", "AWAITING_SYLLABUS", "SUMMARY", True, False, 3))
    t = build(reviewer=reviewer)
    r = t.p.process(message(attachments=[pdf("t.pdf", b"abc"), pdf("t.pdf", b"abc")]))
    assert r.decision.rule == "R5"
    assert r.case_id == "BU-TC-2026-0001"
    assert r.detail == "case BU-TC-2026-0001 opened; 1 file(s) stored, 1 skipped; receipt sent; review: SUMMARY"
    rec = t.cases.records["BU-TC-2026-0001"]
    assert rec.status == "INTAKE" and rec.bu_id == "U1" and rec.student_message_id == "msg-1" and rec.student_references == "ref-1"
    assert rec.thread_subject == "Received [BU-TC-2026-0001]"
    assert t.cases.receipts == {"BU-TC-2026-0001": "sent-1"}
    out, kind, case_id = t.sender.messages[0]
    assert kind == "receipt" and case_id == "BU-TC-2026-0001"
    assert out.text_body == "Hi Ada, case BU-TC-2026-0001 on March 5, 2026"
    statuses = [d.status for d in t.documents.recorded]
    assert statuses == ["stored", "rejected"]
    assert t.documents.recorded[1].reject_reason == "a copy of this file was already received"
    assert len(t.files.saved) == 1
    (_, student, docs, replacement) = reviewer.calls[0]
    assert student.name == "Ada Lovelace" and student.program == "CS" and not replacement
    assert [d.file_name for d in docs] == ["t.pdf"]
    assert t.mail.moves == [("INBOX", 7, "BU-Transfer/awaiting_syllabus")]
    assert t.mail.copies == [("INBOX", 7, "BU-Transfer/Cases/BU-TC-2026-0001")]


def test_receipt_not_sent_is_stated_and_review_failure_defers():
    t = build(sender=FakeSender(sent=False), reviewer=Reviewer(error=RuntimeError("model down")))
    r = t.p.process(message(attachments=[pdf()]))
    assert r.detail == "case BU-TC-2026-0001 opened; 1 file(s) stored, 0 skipped; receipt NOT sent (rate limit); review deferred (RuntimeError)"
    assert t.cases.receipts == {}
    assert t.mail.moves[0][2] == "BU-Transfer/intake"   # stays in 01-Intake


def test_syllabus_reply_all_in_runs_matching_then_packets():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "READY_FOR_EVALUATOR", owner="student@example.edu")
    intake = Intake(SyllabusIntakeResult("1 syllabus(es) attached (CS 101); 0 file(s) fit no course; 0 still missing; acknowledgement sent", "matching"))
    matching = Matching()
    t = build(cases=cases, intake=intake, matching=matching)
    r = t.p.process(message(subject="[BU-TC-2026-0001] syllabus", attachments=[pdf("CS101.pdf", b"x")]))
    assert r.decision.rule == "R4"
    assert r.detail == ("1 file(s) stored, 0 skipped; 1 syllabus(es) attached (CS 101); 0 file(s) fit no course; 0 still missing; "
                        "acknowledgement sent; matching: 1 recommendation(s) made; evaluators: 1 packet(s) sent")
    assert matching.cases == ["BU-TC-2026-0001"] and t.packets.cases == ["BU-TC-2026-0001"]
    assert t.mail.moves[0][2] == "BU-Transfer/matching"
    assert intake.calls[0][2].message_id == "msg-1"


def test_syllabus_reply_matching_failure_is_deferred():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "AWAITING_SYLLABUS", owner="student@example.edu")
    intake = Intake(SyllabusIntakeResult("S", "awaiting_syllabus"))
    t = build(cases=cases, intake=intake, matching=Matching(error=RuntimeError("x")))
    r = t.p.process(message(subject="[BU-TC-2026-0001]", attachments=[pdf("CS101.pdf", b"x")]))
    assert r.detail == "1 file(s) stored, 0 skipped; S; matching deferred"
    assert t.packets.cases == []
    assert t.mail.moves[0][2] == "BU-Transfer/awaiting_syllabus"


def test_syllabus_reply_when_nothing_was_waiting_is_reviewed_as_a_replacement():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "NEEDS_INFO", owner="student@example.edu")
    reviewer = Reviewer(ReviewOutcome("intake", "PARSED", "REVIEWED", False, False, 2))
    t = build(cases=cases, intake=Intake(SyllabusIntakeResult("none", "human_review", nothing_waiting=True)), reviewer=reviewer)
    r = t.p.process(message(subject="[BU-TC-2026-0001]", attachments=[pdf("new.pdf", b"x")]))
    assert r.detail == "1 file(s) stored, 0 skipped; reviewed as new documents: REVIEWED"
    assert reviewer.calls[0][3] is True
    assert t.mail.moves[0][2] == "BU-Transfer/intake"


def test_syllabus_reply_nothing_waiting_and_only_unusable_files_tells_the_student():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "NEEDS_INFO", owner="student@example.edu")
    t = build(cases=cases, intake=Intake(SyllabusIntakeResult("none", "human_review", nothing_waiting=True)))
    t.documents.stored_hashes.add(("BU-TC-2026-0001", __import__("hashlib").sha256(b"x").hexdigest()))
    r = t.p.process(message(subject="[BU-TC-2026-0001]", attachments=[pdf("old.pdf", b"x")]))
    assert r.detail == "0 file(s) stored, 1 skipped; nothing new to review; told the student which files could not be used"
    assert t.sender.kinds == ["document_issues"]
    assert t.mail.moves[0][2] == "BU-Transfer/human_review"


def test_syllabus_reply_answering_an_evaluator_question():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "WITH_EVALUATOR", owner="student@example.edu")
    info = InfoAnswers(waiting=True)
    t = build(cases=cases, info=info, intake=Intake(SyllabusIntakeResult("none", "human_review", nothing_waiting=True)))
    r = t.p.process(message(subject="[BU-TC-2026-0001]", attachments=[pdf("a.pdf", b"x")]))
    assert r.detail == "1 file(s) stored, 0 skipped; answer passed to the evaluator"
    assert info.received[0][0] == "BU-TC-2026-0001" and len(info.received[0][2]) == 1


def test_syllabus_intake_failure_goes_to_human_review():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "AWAITING_SYLLABUS", owner="student@example.edu")

    class Broken:
        def receive(self, *a):
            raise OSError("db")

    t = build(cases=cases, intake=Broken())
    r = t.p.process(message(subject="[BU-TC-2026-0001]", attachments=[pdf("a.pdf", b"x")]))
    assert r.detail == "1 file(s) stored; syllabus intake failed (OSError)"
    assert t.mail.moves[0][2] == "BU-Transfer/human_review"


def test_missing_status_folder_row_is_an_error():
    t = build()
    t.p._folders = SimpleNamespace(get_all=lambda: [])
    with pytest.raises(Exception, match="status_folders has no row for 'quarantine'"):
        t.p.process(message(headers={"Authentication-Results": "spf=pass", "Auto-Submitted": "yes"}))


def test_helpers():
    assert mp._reply_subject("RE: Re:  hello") == "Re: hello"
    assert mp._reply_subject("x" * 300) == "Re: " + "x" * 200
    assert mp._format_size(500) == "500 bytes"
    assert mp._format_size(1536) == "2 KB"
    assert mp._format_size(5 * 1024 * 1024 + 300000) == "5.3 MB"
    assert mp._first_name("  Ada  Lovelace") == "Ada" and mp._first_name(None) is None and mp._first_name("") is None
    assert mp._folder_key_for("POSTING_SENT") == "ready_to_post"
    assert mp._folder_key_for("PARSED") == "intake" and mp._folder_key_for(None) == "intake"
    assert mp._folder_key_for("AWAITING_STUDENT") == "awaiting_syllabus"

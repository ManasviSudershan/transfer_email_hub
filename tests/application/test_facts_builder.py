from transfer_agent.domain.routing.router import CaseTagStatus, SenderRole
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.application.facts_builder import DbCaseDirectory, FactsBuilder

from .fakes import FakeCases, FakeIdentities, message, pdf


class Verifier:
    def __init__(self, ok: bool) -> None:
        self.ok = ok
        self.calls: list[tuple[str, str]] = []

    def verify(self, token, sender_email):
        self.calls.append((token, sender_email))
        return self.ok


class Staff:
    def __init__(self, addresses: set[str]) -> None:
        self.addresses = addresses

    def is_staff(self, email: str) -> bool:
        return email in self.addresses

    def posting_addresses(self):
        return sorted(self.addresses)


STUDENT = SenderIdentity(True, False, "U1", "Ada Lovelace", "Fall 2025", "student@example.edu", "CS")
EVALUATOR = SenderIdentity(False, True)
BOTH = SenderIdentity(True, True, "U2")


def builder(identity=STUDENT, cases=None, verifier=None, staff=None, email="student@example.edu"):
    cases = cases or FakeCases()
    return FactsBuilder(FakeIdentities({email: identity}), DbCaseDirectory(cases), MailOptions(user="agent@example.edu"), verifier, staff), cases


def test_plain_student_submission():
    b, _ = builder()
    f = b.build(message(attachments=[pdf()]))
    assert f.sender == SenderRole.Student
    assert f.auth_passed and f.has_attachment and f.has_readable_document
    assert not f.has_unsafe_attachment and not f.auto.is_auto
    assert f.case_tag == CaseTagStatus.NONE
    assert not f.has_decision_tag and not f.decision_token_valid and not f.sender_is_staff


def test_unknown_sender_and_missing_authentication_header():
    b, _ = builder()
    f = b.build(message(from_address="nobody@example.edu", headers={}))
    assert f.sender == SenderRole.Unknown
    assert not f.auth_passed
    assert not f.has_attachment


def test_address_on_both_lists_is_an_evaluator():
    b, _ = builder(BOTH)
    assert b.build(message()).sender == SenderRole.Evaluator


def test_unsafe_attachment_and_unreadable_one():
    b, _ = builder()
    f = b.build(message(attachments=[pdf("a.pdf.exe")]))
    assert f.has_unsafe_attachment and not f.has_readable_document
    g = b.build(message(attachments=[pdf("notes.txt")]))
    assert g.has_attachment and not g.has_readable_document and not g.has_unsafe_attachment


def test_own_mailbox_is_auto_mail():
    b, _ = builder(email="agent@example.edu")
    assert b.build(message(from_address="agent@example.edu")).auto.is_auto


def test_case_tag_resolution():
    cases = FakeCases()
    cases.add("BU-TC-2026-0001", "INTAKE", owner="Student@Example.edu")
    cases.add("BU-TC-2026-0002", "INTAKE", owner="other@example.edu")
    b, _ = builder(cases=cases)
    assert b.build(message(subject="Re: [BU-TC-2026-0001] x")).case_tag == CaseTagStatus.OwnedBySender
    assert b.build(message(subject="[BU-TC-2026-0002]")).case_tag == CaseTagStatus.OwnedByOther
    assert b.build(message(subject="[BU-TC-2026-0099]")).case_tag == CaseTagStatus.Unknown
    assert b.build(message(subject="no tag")).case_tag == CaseTagStatus.NONE


def test_decision_tag_needs_a_verifier_that_accepts():
    subject = "Re: packet [DEC-12.1.abcdef0123456789]"
    without, _ = builder(EVALUATOR)
    f = without.build(message(subject=subject))
    assert f.has_decision_tag and not f.decision_token_valid

    ok = Verifier(True)
    b, _ = builder(EVALUATOR, verifier=ok)
    f = b.build(message(subject=subject))
    assert f.decision_token_valid
    assert ok.calls == [("DEC-12.1.abcdef0123456789", "student@example.edu")]

    bad, _ = builder(EVALUATOR, verifier=Verifier(False))
    assert not bad.build(message(subject=subject)).decision_token_valid
    # no tag: the verifier is never asked
    b2 = Verifier(True)
    plain, _ = builder(verifier=b2)
    plain.build(message())
    assert b2.calls == []


def test_posted_command_and_staff_sender():
    b, _ = builder(staff=Staff({"student@example.edu"}))
    f = b.build(message(subject="POSTED", body="POSTED BU-TC-2026-0001"))
    assert f.has_posted_command and f.sender_is_staff
    other, _ = builder(staff=Staff({"someone@else.edu"}))
    assert not other.build(message(body="POSTED BU-TC-2026-0001")).sender_is_staff


def test_course_link_in_body():
    b, _ = builder()
    f = b.build(message(body="Syllabus for CS 101: https://example.edu/cs101/syllabus.pdf"))
    assert f.has_course_link
    assert not b.build(message(body="thanks")).has_course_link

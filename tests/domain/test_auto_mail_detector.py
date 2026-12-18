import pytest

from transfer_agent.domain.routing import auto_mail_detector, machine_address, outbound_rules
from transfer_agent.domain.routing.auto_mail_detector import AutoMailKind

OWN = "bu.transfer.intake@gmail.com"


def detect(from_, subject, *headers):
    return auto_mail_detector.detect({k.upper(): v for k, v in headers}, from_, subject, OWN)


def test_normal_student_mail_is_not_auto():
    assert not detect("jordan@example.com", "Transfer credit: my transcripts").is_auto


def test_evaluator_reply_with_auto_submitted_no_is_not_auto():
    assert not detect("eval@example.com", "Re: [BU-TC-2026-0001] packet", ("Auto-Submitted", "no")).is_auto


def test_own_mailbox_is_ignored():
    assert detect(OWN.upper(), "anything").kind == AutoMailKind.OwnMessage


@pytest.mark.parametrize("value", ["auto-replied", "auto-generated", "Auto-Replied; owner-email=x@y.z"])
def test_auto_submitted_other_than_no_is_an_auto_reply(value):
    assert detect("a@example.com", "Re: hello", ("Auto-Submitted", value)).kind == AutoMailKind.AutoReply


def test_exchange_out_of_office_is_an_auto_reply():
    assert detect("a@example.com", "Re: hello", ("X-Auto-Response-Suppress", "All")).kind == AutoMailKind.AutoReply


def test_empty_return_path_is_a_bounce():
    assert detect("a@example.com", "Re: hello", ("Return-Path", "<>")).kind == AutoMailKind.Bounce


def test_failed_recipients_header_is_a_bounce():
    assert detect("a@example.com", "x", ("X-Failed-Recipients", "gone@example.com")).kind == AutoMailKind.Bounce


@pytest.mark.parametrize("from_", [
    "mailer-daemon@googlemail.com", "MAILER-DAEMON@example.com", "postmaster@example.com", "no-reply@accounts.google.com",
    "noreply@example.com", "bounces+12345@mail.example.com", "googlecommunityteam-noreply@google.com",
    "alerts.no-reply@bank.example.com", "DoNotReply@registrar.example.edu",
])
def test_machine_senders_are_ignored(from_):
    assert detect(from_, "Hello").is_auto


@pytest.mark.parametrize("from_", ["jordan.lee@example.com", "bounce.house.fan@example.com", "noah.reply@example.com", "registrar@bu.edu"])
def test_real_people_and_offices_are_not_machine_senders(from_):
    assert not machine_address.is_machine(from_)


@pytest.mark.parametrize("header,value", [
    ("Precedence", "bulk"), ("Precedence", "junk"), ("List-Id", "<news.example.com>"), ("List-Unsubscribe", "<mailto:leave@example.com>"),
])
def test_newsletters_and_lists_are_bulk(header, value):
    assert detect("a@example.com", "Weekly digest", (header, value)).kind == AutoMailKind.Bulk


@pytest.mark.parametrize("subject", [
    "Automatic reply: Transfer credit", "Out of Office: back Monday", "  Undeliverable: Your transcripts",
    "Delivery Status Notification (Failure)", "Mail delivery failed: returning message to sender",
])
def test_auto_and_bounce_subjects_are_ignored(subject):
    assert detect("a@example.com", subject).is_auto


@pytest.mark.parametrize("subject", [
    "Question about out of office hours for the registrar", "Auto transmission course (AUTO 101) transfer", "Re: Automatic transfer of my credits?",
])
def test_real_questions_that_merely_contain_the_words_are_not_auto(subject):
    assert not detect("student@example.com", subject).is_auto


# ---- OutboundRules ----
def test_normal_recipient_is_allowed():
    assert outbound_rules.check("jordan@example.com", OWN, 0).allowed


def test_never_send_to_own_mailbox():
    assert not outbound_rules.check("BU.Transfer.Intake@gmail.com", OWN, 0).allowed


@pytest.mark.parametrize("to", ["mailer-daemon@googlemail.com", "noreply@example.com"])
def test_never_send_to_machine_addresses(to):
    assert not outbound_rules.check(to, OWN, 0).allowed


@pytest.mark.parametrize("already_sent,allowed", [(5, True), (40, True), (1000, True)])
def test_no_rate_limit_by_default(already_sent, allowed):
    assert outbound_rules.check("jordan@example.com", OWN, already_sent).allowed == allowed


@pytest.mark.parametrize("already_sent,allowed", [(5, True), (29, True), (30, False)])
def test_the_limit_still_works_when_one_is_given(already_sent, allowed):
    assert outbound_rules.check("jordan@example.com", OWN, already_sent, limit=30).allowed == allowed

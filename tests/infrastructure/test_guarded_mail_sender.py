from __future__ import annotations

import pytest

from transfer_agent.domain.routing import outbound_rules
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender, SendOutcome


class _Mail:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)
        return "id-1"


class _Log:
    def __init__(self, recent=0):
        self.records = []
        self.recent = recent

    def count_sent_last_hour(self, to):
        return self.recent

    def record(self, to, subject, message_id, kind, blocked, reason, case_id=None):
        self.records.append((to, subject, message_id, kind, blocked, reason, case_id))


def _sender(log=None):
    mail = _Mail()
    log = log or _Log()
    return GuardedMailSender(mail, log, MailOptions(user="Agent@Example.com")), mail, log


def test_sends_and_records_the_message_id():
    sender, mail, log = _sender()
    out = sender.send(OutboundMessage("student@example.com", "Hello", "body"), "receipt", "BU-TC-2026-0001")
    assert out == SendOutcome(True, "id-1", None)
    assert len(mail.sent) == 1
    assert log.records == [("student@example.com", "Hello", "id-1", "receipt", False, None, "BU-TC-2026-0001")]


def test_blocks_the_systems_own_mailbox():
    sender, mail, log = _sender()
    out = sender.send(OutboundMessage("agent@example.com", "Hi", "b"), "x")
    assert out == SendOutcome(False, None, "recipient is the system's own mailbox")
    assert mail.sent == []
    assert log.records[0][4] is True and log.records[0][5] == "recipient is the system's own mailbox"


@pytest.mark.parametrize("to", ["no-reply@school.edu", "mailer-daemon@x.com"])
def test_blocks_machine_addresses(to):
    sender, mail, log = _sender()
    out = sender.send(OutboundMessage(to, "Hi", "b"), "x")
    assert out.sent is False and "machine address" in out.blocked_reason
    assert mail.sent == []


def test_rate_limit_is_off_by_default_but_works_when_enabled(monkeypatch):
    sender, mail, _ = _sender(_Log(recent=99))
    assert sender.send(OutboundMessage("a@b.com", "s", "b"), "k").sent is True
    monkeypatch.setattr(outbound_rules, "MAX_PER_RECIPIENT_PER_HOUR", 5)
    out = sender.send(OutboundMessage("a@b.com", "s", "b"), "k")
    assert out.sent is False and out.blocked_reason.startswith("rate limit: 99 emails")

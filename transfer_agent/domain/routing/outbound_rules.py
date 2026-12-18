"""Guard on outgoing mail: never to the system's own mailbox, never to a machine address.

The per-recipient rate limit has been switched off (limit 0 = no limit); set MAX_PER_RECIPIENT_PER_HOUR to a number
to bring the circuit breaker back.
"""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.domain.routing import machine_address

MAX_PER_RECIPIENT_PER_HOUR = 0


@dataclass(frozen=True, slots=True)
class SendDecision:
    allowed: bool
    reason: str | None


OK = SendDecision(True, None)
SendDecision.OK = OK  # type: ignore[attr-defined]


def check(to: str, own_address: str, sent_to_recipient_last_hour: int, limit: int = MAX_PER_RECIPIENT_PER_HOUR) -> SendDecision:
    recipient = to.strip().lower()
    if recipient == own_address.strip().lower():
        return SendDecision(False, "recipient is the system's own mailbox")
    if machine_address.is_machine(recipient):
        return SendDecision(False, "recipient is a machine address (no-reply, mailer-daemon, bounce)")
    if limit > 0 and sent_to_recipient_last_hour >= limit:
        return SendDecision(False, f"rate limit: {sent_to_recipient_last_hour} emails already sent to this recipient in the last hour (limit {limit})")
    return OK

"""Addresses no person reads: never reply to them, never accept them as a student or evaluator."""
from __future__ import annotations

# Matched anywhere in the local part: "googlecommunityteam-noreply@google.com" is a machine address too.
_CONTAINS = ("noreply", "no-reply", "no_reply", "donotreply", "do-not-reply", "do_not_reply")

# Matched against the whole local part (after dropping a "+tag"), so a person named "Bounce" is not caught by accident.
_EXACT = ("mailer-daemon", "postmaster", "bounce", "bounces", "notifications", "notification")


def is_machine(address: str) -> bool:
    at = address.rfind("@")
    if at <= 0:
        return False
    local = address[:at].strip().lower()
    plus = local.find("+")
    if plus > 0:
        local = local[:plus]  # "bounces+abc123" style VERP addresses
    return local in _EXACT or any(c in local for c in _CONTAINS)

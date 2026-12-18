"""Routing rule R1 (plan section 5): auto-replies, bounces and newsletters get no reply and no processing.

Pure code, no AI. Checked in a fixed order so the reason is stable; any single signal is enough.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum

from transfer_agent.domain.routing import machine_address


class AutoMailKind(Enum):
    NONE = 0
    OwnMessage = 1
    AutoReply = 2
    Bounce = 3
    Bulk = 4


@dataclass(frozen=True, slots=True)
class AutoMailVerdict:
    kind: AutoMailKind
    reason: str

    @property
    def is_auto(self) -> bool:
        return self.kind != AutoMailKind.NONE


NORMAL = AutoMailVerdict(AutoMailKind.NONE, "")
AutoMailVerdict.NORMAL = NORMAL  # type: ignore[attr-defined]

_SUBJECT_PREFIXES = (
    "automatic reply:", "auto reply:", "autoreply:", "auto:", "out of office:", "out of office autoreply",
    "undeliverable:", "undelivered mail returned to sender", "delivery status notification", "mail delivery failed",
    "mail delivery subsystem", "returned mail:", "failure notice",
)

_BOUNCE_PREFIXES = ("undeliver", "delivery", "mail delivery", "returned", "failure")


def detect(headers: Mapping[str, str], from_address: str, subject: str, own_address: str) -> AutoMailVerdict:
    lowered = {k.lower(): v for k, v in headers.items()}

    def h(name: str) -> str:
        v = lowered.get(name.lower())
        return v.strip() if v is not None else ""

    from_ = from_address.strip().lower()

    # The system never accepts mail from its own mailbox (stops it processing what it sent itself).
    if len(from_) > 0 and from_ == own_address.strip().lower():
        return AutoMailVerdict(AutoMailKind.OwnMessage, "sent from the system's own mailbox")

    # RFC 3834: any Auto-Submitted value other than "no" means a machine wrote it.
    auto_submitted = h("Auto-Submitted")
    if len(auto_submitted) > 0 and not auto_submitted.lower().startswith("no"):
        return AutoMailVerdict(AutoMailKind.AutoReply, f"Auto-Submitted: {auto_submitted}")

    # Exchange / Outlook out-of-office and delivery-receipt suppression.
    if len(h("X-Auto-Response-Suppress")) > 0:
        return AutoMailVerdict(AutoMailKind.AutoReply, "X-Auto-Response-Suppress present")

    if len(h("X-Failed-Recipients")) > 0:
        return AutoMailVerdict(AutoMailKind.Bounce, "X-Failed-Recipients present")

    # A bounce has an empty envelope sender: Return-Path: <>
    return_path = h("Return-Path")
    if return_path in ("<>", "<  >"):
        return AutoMailVerdict(AutoMailKind.Bounce, "empty Return-Path (null sender)")

    if machine_address.is_machine(from_):
        return AutoMailVerdict(AutoMailKind.Bounce, f"sender is a machine address ({from_})")

    precedence = h("Precedence").lower()
    if precedence in ("bulk", "junk", "list", "auto_reply"):
        return AutoMailVerdict(AutoMailKind.Bulk, f"Precedence: {precedence}")

    if len(h("List-Id")) > 0 or len(h("List-Unsubscribe")) > 0:
        return AutoMailVerdict(AutoMailKind.Bulk, "mailing list / newsletter headers")

    s = subject.lstrip().lower()
    prefix = next((p for p in _SUBJECT_PREFIXES if s.startswith(p)), None)
    if prefix is not None:
        kind = AutoMailKind.Bounce if prefix.startswith(_BOUNCE_PREFIXES) else AutoMailKind.AutoReply
        return AutoMailVerdict(kind, f'subject starts with "{prefix}"')

    return NORMAL

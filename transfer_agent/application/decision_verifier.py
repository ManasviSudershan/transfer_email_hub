"""Port of DecisionVerifier.cs.

Task 6.2: a [DEC-...] tag is trusted only when ALL of these hold: it is well formed; it names a packet we sent; it was sent to the address the reply
comes from; and the signature matches the case, packet, version and that evaluator. Anything else is a forged, forwarded or edited reply and is
quarantined. A genuine reply to a packet that is no longer open (already decided, or replaced by a newer one) is not an attack: it gets a short
explanation and changes nothing (DecisionCapture).
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from transfer_agent.domain.decisions import decision_token
from transfer_agent.data.repositories.packet_repository import PacketRepository
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions


@runtime_checkable
class IDecisionVerifier(Protocol):
    def verify(self, token: str | None, sender_email: str) -> bool: ...


class DecisionVerifier:
    def __init__(self, packets: PacketRepository, options: DecisionOptions) -> None:
        self._packets = packets
        self._options = options

    def verify(self, token: str | None, sender_email: str) -> bool:
        parsed = decision_token.parse(token)
        if parsed is None or sender_email is None or sender_email.strip() == "":
            return False
        packet = self._packets.get(parsed.packet_id)
        if packet is None or packet.version != parsed.version:
            return False
        if packet.evaluator_email.strip().lower() != sender_email.strip().lower():
            return False
        return decision_token.verify(self._options.key(), token, packet.case_id, sender_email) == decision_token.TokenCheck.Valid

from __future__ import annotations

import pytest

from transfer_agent.domain.decisions import decision_token
from transfer_agent.data.repositories.packet_repository import PacketRecord
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions
from transfer_agent.application.decision_verifier import DecisionVerifier

KEY = "0123456789abcdef0123"


class _Packets:
    def __init__(self, packet):
        self.packet = packet

    def get(self, packet_id):
        return self.packet if self.packet is not None and self.packet.packet_id == packet_id else None


def _packet(version=2):
    return PacketRecord(7, "BU-TC-2026-0001", "CS", "Eval@BU.example", "E", version, "open")


def _token(version=2, email="eval@bu.example", case="BU-TC-2026-0001"):
    return decision_token.create(KEY.encode(), case, 7, version, email)


def test_key_requires_16_characters():
    assert DecisionOptions(KEY).key() == KEY.encode("utf-8")
    for bad in ("", "   ", "short"):
        with pytest.raises(RuntimeError):
            DecisionOptions(bad).key()


def test_options_from_config():
    assert DecisionOptions.from_config({"Decision": {"HmacKey": KEY}}).hmac_key == KEY
    assert DecisionOptions.from_config({}).hmac_key == ""


def test_verifier_accepts_a_genuine_token_case_insensitively():
    v = DecisionVerifier(_Packets(_packet()), DecisionOptions(KEY))
    assert v.verify(_token(), "  EVAL@bu.example ") is True


def test_verifier_rejects_everything_else():
    v = DecisionVerifier(_Packets(_packet()), DecisionOptions(KEY))
    assert v.verify(None, "eval@bu.example") is False
    assert v.verify("garbage", "eval@bu.example") is False
    assert v.verify(_token(), "") is False
    assert v.verify(_token(), "other@bu.example") is False            # forwarded to someone else
    assert v.verify(_token(version=1), "eval@bu.example") is False     # older packet version
    assert v.verify(_token(case="BU-TC-2026-0002"), "eval@bu.example") is False
    assert DecisionVerifier(_Packets(None), DecisionOptions(KEY)).verify(_token(), "eval@bu.example") is False

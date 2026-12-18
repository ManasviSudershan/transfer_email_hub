import re

import pytest

from transfer_agent.domain.decisions import decision_token, mailto_link
from transfer_agent.domain.decisions.decision_token import TokenCheck

KEY = b"unit-test-secret-key-0123456789"
CASE = "BU-TC-2026-0042"
EVAL = "dr.morgan@bu.edu"


def token():
    return decision_token.create(KEY, CASE, 7, 2, EVAL)


def test_a_token_has_the_agreed_shape_and_verifies():
    t = token()
    assert re.match(r"^DEC-7\.2\.[0-9a-f]{16}\Z", t)
    assert decision_token.verify(KEY, t, CASE, EVAL) == TokenCheck.Valid


def test_the_token_is_stable_and_ignores_letter_case_of_the_case_and_the_address():
    assert token() == decision_token.create(KEY, CASE.lower(), 7, 2, "  DR.Morgan@BU.edu ")
    assert decision_token.verify(KEY, token().upper(), CASE, EVAL) == TokenCheck.Valid


def test_the_mac_is_byte_identical_to_the_dotnet_algorithm():
    # HMAC-SHA256 over "CASE|packet|version|email" (UTF-8), lower-case hex, first 16 characters.
    import hashlib
    import hmac
    expected = hmac.new(KEY, b"BU-TC-2026-0042|7|2|dr.morgan@bu.edu", hashlib.sha256).hexdigest()[:16]
    assert token() == f"DEC-7.2.{expected}"


def test_a_different_evaluator_case_or_key_fails():
    t = token()
    assert decision_token.verify(KEY, t, CASE, "someone.else@bu.edu") == TokenCheck.BadSignature
    assert decision_token.verify(KEY, t, "BU-TC-2026-0043", EVAL) == TokenCheck.BadSignature
    assert decision_token.verify(b"another-secret-key-0123456789ab", t, CASE, EVAL) == TokenCheck.BadSignature


def test_a_changed_packet_number_or_version_or_signature_fails():
    mac = token()[-16:]
    assert decision_token.verify(KEY, f"DEC-8.2.{mac}", CASE, EVAL) == TokenCheck.BadSignature
    assert decision_token.verify(KEY, f"DEC-7.3.{mac}", CASE, EVAL) == TokenCheck.BadSignature
    assert decision_token.verify(KEY, f"DEC-7.2.{'0' * 16}", CASE, EVAL) == TokenCheck.BadSignature


@pytest.mark.parametrize("tok", [
    "", "DEC-", "DEC-7.2", "DEC-x.2.0123456789abcdef", "DEC-0.1.0123456789abcdef", "DEC-7.2.0123456789abcde",
    "DEC-7.2.0123456789abcdeg", "TOKEN-7.2.0123456789abcdef", "DEC-7.2.0123456789abcdef.extra",
])
def test_malformed_tokens_are_reported_as_such(tok):
    assert decision_token.verify(KEY, tok, CASE, EVAL) == TokenCheck.Malformed


def test_parse_returns_the_parts_without_trusting_them():
    p = decision_token.parse(token())
    assert p.packet_id == 7
    assert p.version == 2
    assert decision_token.parse(None) is None


def test_the_reply_link_carries_the_subject_and_the_body_encoded():
    link = mailto_link.build("bu.transfer.intake@gmail.com", "[BU-TC-2026-0042][DEC-7.2.abc] Decision needed: A & B", "C1: APPROVE CAS CS 112\r\n")
    assert link.startswith("mailto:bu.transfer.intake@gmail.com?subject=")
    assert "%5BBU-TC-2026-0042%5D%5BDEC-7.2.abc%5D%20Decision%20needed%3A%20A%20%26%20B" in link
    assert link.endswith("&body=C1%3A%20APPROVE%20CAS%20CS%20112%0D%0A")

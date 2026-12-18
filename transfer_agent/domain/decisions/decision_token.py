"""Task 6.2: the [DEC-...] tag in the subject of an evaluator packet.

It is an HMAC of the case, the packet, its version and the evaluator's address, made with a secret key that only the
system has. A reply that was forwarded to someone else, edited, copied to another case, or that answers an older version
of the packet fails the check. Format: DEC-<packet id>.<version>.<16 hex characters of the HMAC-SHA256>.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from enum import Enum

_MAC_CHARS = 16
_HEX = frozenset("0123456789abcdefABCDEF")
_INT = re.compile(r"^\s*([+-]?[0-9]+)\s*$")


class TokenCheck(Enum):
    Valid = 0
    Malformed = 1
    BadSignature = 2


@dataclass(frozen=True, slots=True)
class ParsedToken:
    packet_id: int
    version: int
    mac: str


def _try_int(text: str) -> int | None:
    m = _INT.match(text)
    if m is None:
        return None
    n = int(m.group(1))
    return n if -2147483648 <= n <= 2147483647 else None


def create(key: bytes, case_id: str, packet_id: int, version: int, evaluator_email: str) -> str:
    return f"DEC-{packet_id}.{version}.{_mac(key, case_id, packet_id, version, evaluator_email)}"


def parse(token: str | None) -> ParsedToken | None:
    if token is None or token.strip() == "" or not token[:4].upper() == "DEC-":
        return None
    parts = token[4:].split(".")
    if len(parts) != 3:
        return None
    packet = _try_int(parts[0])
    version = _try_int(parts[1])
    if packet is None or version is None or packet <= 0 or version <= 0:
        return None
    if len(parts[2]) != _MAC_CHARS or not all(c in _HEX for c in parts[2]):
        return None
    return ParsedToken(packet, version, parts[2].lower())


def verify(key: bytes, token: str, case_id: str, evaluator_email: str) -> TokenCheck:
    """The packet id and version come from the token itself; the case and the evaluator come from what we know about the sender and the packet."""
    parsed = parse(token)
    if parsed is None:
        return TokenCheck.Malformed
    expected = _mac(key, case_id, parsed.packet_id, parsed.version, evaluator_email)
    return TokenCheck.Valid if hmac.compare_digest(expected.encode("ascii"), parsed.mac.encode("ascii")) else TokenCheck.BadSignature


def _mac(key: bytes, case_id: str, packet_id: int, version: int, evaluator_email: str) -> str:
    message = f"{case_id.strip().upper()}|{packet_id}|{version}|{evaluator_email.strip().lower()}"
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest().lower()[:_MAC_CHARS]

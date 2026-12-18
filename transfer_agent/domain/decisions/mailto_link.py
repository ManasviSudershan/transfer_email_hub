"""A mailto: link that opens a reply with the subject and body already filled in (works in every mail client, no app needed)."""
from __future__ import annotations

from urllib.parse import quote


def _escape(value: str) -> str:
    """Uri.EscapeDataString: everything except the unreserved characters A-Z a-z 0-9 - . _ ~ is percent-encoded (UTF-8, upper-case hex)."""
    return quote(value, safe="-._~")


def build(to: str, subject: str, body: str) -> str:
    normalised = body.replace("\r\n", "\n").replace("\n", "\r\n")
    return f"mailto:{_escape(to).replace('%40', '@')}?subject={_escape(subject)}&body={_escape(normalised)}"

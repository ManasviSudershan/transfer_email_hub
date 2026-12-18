"""Port of MailModels.cs."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Sequence


class CaseInsensitiveHeaders(dict):
    """Header name -> value; names are matched ignoring case (the C# dictionary uses StringComparer.OrdinalIgnoreCase)."""

    def __init__(self, items: Mapping[str, str] | None = None) -> None:
        super().__init__()
        self._lower: dict[str, str] = {}
        for k, v in (items or {}).items():
            self[k] = v

    def __setitem__(self, key: str, value: str) -> None:
        existing = self._lower.get(key.lower())
        if existing is not None and existing != key:
            super().__delitem__(existing)
        self._lower[key.lower()] = key
        super().__setitem__(key, value)

    def __getitem__(self, key: str) -> str:
        return super().__getitem__(self._lower.get(key.lower(), key))

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key.lower() in self._lower

    def get(self, key: str, default=None):  # type: ignore[override]
        return self[key] if key in self else default


@dataclass(frozen=True, slots=True)
class MailAttachment:
    file_name: str
    content_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class MessageRef:
    """Lightweight listing entry: enough to decide whether a message is new without downloading it."""
    folder: str
    uid: int
    message_id: str
    subject: str


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """Message-ID, In-Reply-To and References are stored without angle brackets."""
    folder: str
    uid: int
    message_id: str
    in_reply_to: str | None
    references: Sequence[str]
    from_address: str
    from_name: str | None
    to: Sequence[str]
    subject: str
    date: datetime
    text_body: str
    html_body: str | None
    headers: Mapping[str, str]
    attachments: Sequence[MailAttachment]


@dataclass(frozen=True, slots=True)
class OutboundMessage:
    to: str
    subject: str
    text_body: str
    html_body: str | None = None
    in_reply_to: str | None = None
    references: Sequence[str] | None = None
    attachments: Sequence[MailAttachment] | None = None
    headers: Mapping[str, str] | None = None

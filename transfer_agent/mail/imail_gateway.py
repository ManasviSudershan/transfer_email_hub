"""Port of IMailGateway.cs. One implementation per mail provider (ImapMailGateway now, a Graph gateway if Outlook is ever used).
Not thread-safe: one worker loop owns one gateway."""
from __future__ import annotations

from datetime import timedelta
from typing import Iterable, Protocol, Sequence, runtime_checkable

from transfer_agent.mail.mail_models import InboundMessage, MessageRef, OutboundMessage


@runtime_checkable
class IMailGateway(Protocol):
    def connect(self) -> None:
        """Safe to call repeatedly: logs in again only if the connection was lost."""
        ...

    def list_folders(self) -> Sequence[str]: ...

    def count_messages(self, folder: str) -> int: ...

    def ensure_folders(self, folders: Iterable[str]) -> None:
        """Creates any folder in the list that does not exist yet (Gmail shows them as labels)."""
        ...

    def list_messages(self, folder: str = "INBOX") -> Sequence[MessageRef]:
        """Every message in the folder, oldest first, headers only. Read/unread is ignored on purpose: a person opening a message in
        Outlook must not hide it from the worker. The caller skips Message-IDs it has already processed."""
        ...

    def get_message(self, folder: str, uid: int) -> InboundMessage: ...

    def copy(self, folder: str, uid: int, destination: str) -> None:
        """Adds the message to another folder (a Gmail label) without removing it from this one."""
        ...

    def move(self, folder: str, uid: int, destination: str) -> None: ...

    def append(self, folder: str, message: OutboundMessage) -> None:
        """Files a copy of a message in one of our own folders without sending it. Gateways that cannot do this simply skip it."""
        ...

    def send(self, message: OutboundMessage) -> str:
        """Returns the Message-ID (no angle brackets) of the message as sent, for threading."""
        ...

    def wait_for_new_mail(self, timeout: timedelta) -> bool:
        """Waits (IMAP IDLE) until the INBOX grows or the timeout passes. True if new mail arrived."""
        ...

    def close(self) -> None: ...

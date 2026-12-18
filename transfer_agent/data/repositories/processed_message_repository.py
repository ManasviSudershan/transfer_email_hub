"""Port of ProcessedMessageRepository.cs.

Idempotency by Message-ID. A message is CLAIMED before any agent runs (at-most-once), then COMPLETED after routing. A claim with no
completion means the worker died mid-way: it is reported by get_stuck for a person to decide, never silently re-run, because a re-run
could send a second receipt or decision email.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

from transfer_agent.data.connection import SqlConnectionFactory, map_rows

MAX_KEY_LENGTH = 400


@dataclass(frozen=True, slots=True)
class StuckMessage:
    message_id: str
    sender: str | None
    subject: str | None
    claimed_at: datetime


class ProcessedMessageRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    @staticmethod
    def key(message_id: str) -> str:
        """Very long Message-IDs are stored as a hash so they still fit the primary key."""
        mid = message_id.strip().strip("<>")
        return mid if len(mid) <= MAX_KEY_LENGTH else "sha256:" + hashlib.sha256(mid.encode("utf-8")).hexdigest().upper()

    def is_known(self, message_id: str) -> bool:
        return int(self._f.scalar("SELECT COUNT(*) FROM processed_messages WHERE message_id = @id", {"id": self.key(message_id)})) > 0

    def try_claim(self, message_id: str, sender: str | None, subject: str | None) -> bool:
        """True if this caller now owns the message. False if it was already claimed or processed (duplicate or restart)."""
        inserted = self._f.execute(
            "INSERT INTO processed_messages (message_id, sender, subject) VALUES (@id, @sender, @subject) ON CONFLICT (message_id) DO NOTHING",
            {"id": self.key(message_id), "sender": sender,
             "subject": subject[:500] if subject is not None and len(subject) > 500 else subject})
        return inserted > 0

    def complete(self, message_id: str, routed_to: str | None, outcome: str | None, case_id: str | None = None) -> None:
        self._f.execute(
            """UPDATE processed_messages SET status = 'done', routed_to = @routedTo, outcome = @outcome, case_id = @caseId, completed_at = now()
              WHERE message_id = @id""",
            {"id": self.key(message_id), "routedTo": routed_to,
             "outcome": outcome[:500] if outcome is not None and len(outcome) > 500 else outcome, "caseId": case_id})

    def get_case_ids(self, message_ids: Iterable[str]) -> dict[str, str]:
        """The case each already-processed message belongs to (message key -> case id); messages with no case are left out."""
        keys = list(dict.fromkeys(self.key(m) for m in message_ids))
        if not keys:
            return {}
        rows = self._f.query("SELECT message_id AS id, case_id AS caseid FROM processed_messages WHERE case_id IS NOT NULL AND message_id IN @keys", {"keys": keys})
        return {r["id"]: r["caseid"] for r in rows}

    def get_stuck(self, older_than: timedelta) -> list[StuckMessage]:
        return map_rows(StuckMessage, self._f.query(
            """SELECT message_id AS MessageId, sender AS Sender, subject AS Subject, claimed_at AS ClaimedAt
              FROM processed_messages
              WHERE status = 'processing' AND claimed_at <= @cutoff ORDER BY claimed_at""",
            {"cutoff": datetime.now(timezone.utc) - older_than}))

"""Port of StatusRepository.cs: what the student was last told and what was sent to Credit Evaluation staff to post."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from transfer_agent.data.connection import SqlConnectionFactory


@dataclass(frozen=True, slots=True)
class PostingBatch:
    batch_id: int
    recipient: str
    row_count: int
    sent_at: datetime


class StatusRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def last_signature(self, case_id: str) -> str | None:
        return self._f.scalar("SELECT signature FROM status_notifications WHERE case_id = @caseId ORDER BY notification_id DESC LIMIT 1", {"caseId": case_id})

    def record_notification(self, case_id: str, signature: str, reason: str) -> None:
        self._f.execute("INSERT INTO status_notifications (case_id, signature, reason) VALUES (@caseId, @signature, @reason)",
                        {"caseId": case_id, "signature": signature, "reason": reason})

    def get_cases_ready_to_post(self) -> list[str]:
        """Cases whose credit is decided and not yet in a posting list."""
        return [r[0] for r in self._f.query_rows("SELECT case_id FROM cases WHERE status = 'READY_TO_POST' ORDER BY case_id")]

    def last_batch_at(self) -> datetime | None:
        return self._f.scalar("SELECT MAX(sent_at) FROM posting_batches")

    def add_batch(self, recipient: str, message_id: str, items: Sequence[tuple[str, int]]) -> int:
        """``items``: (case_id, course_id) pairs. Returns the batch id."""
        with self._f.transaction() as tx:
            batch_id = int(tx.scalar("INSERT INTO posting_batches (recipient, row_count, message_id) VALUES (@recipient, @n, @messageId) RETURNING batch_id",
                                     {"recipient": recipient, "n": len(items), "messageId": message_id}))
            for case_id, course_id in items:
                tx.execute("INSERT INTO posting_items (batch_id, case_id, course_id) VALUES (@id, @caseId, @courseId)",
                           {"id": batch_id, "caseId": case_id, "courseId": course_id})
        return batch_id

    def get_posted_course_ids(self, case_id: str) -> list[int]:
        """Courses of a case already handed to staff in an earlier list."""
        return [int(r[0]) for r in self._f.query_rows("SELECT course_id FROM posting_items WHERE case_id = @caseId", {"caseId": case_id})]

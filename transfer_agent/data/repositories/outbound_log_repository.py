"""Port of OutboundLogRepository.cs: every email the system sends (or refuses to send) is recorded."""
from __future__ import annotations

from transfer_agent.data.connection import SqlConnectionFactory


class OutboundLogRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def count_sent_last_hour(self, to: str) -> int:
        return int(self._f.scalar(
            "SELECT COUNT(*) FROM outbound_log WHERE to_address = @to AND NOT blocked AND sent_at >= now() - interval '1 hour'",
            {"to": to.strip().lower()}))

    def record(self, to: str, subject: str, message_id: str | None, kind: str | None, blocked: bool, block_reason: str | None,
               case_id: str | None = None) -> None:
        self._f.execute(
            """INSERT INTO outbound_log (to_address, subject, message_id, kind, blocked, block_reason, case_id)
              VALUES (@to, @subject, @messageId, @kind, @blocked, @blockReason, @caseId)""",
            {"to": to.strip().lower(), "subject": subject[:500] if len(subject) > 500 else subject,
             "messageId": message_id, "kind": kind, "blocked": blocked, "blockReason": block_reason, "caseId": case_id})

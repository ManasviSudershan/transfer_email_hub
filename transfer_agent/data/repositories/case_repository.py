"""Port of CaseRepository.cs."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from transfer_agent.data.connection import SqlConnectionFactory, map_row


@dataclass(frozen=True, slots=True)
class CaseRecord:
    case_id: str
    bu_id: str
    status: str
    thread_subject: str
    student_message_id: str | None
    student_references: str | None
    receipt_message_id: str | None
    created_at: datetime | None = None


class CaseRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def reserve_case_id(self, year: int) -> str:
        """BU-TC-2026-0042: numbering restarts each year. One INSERT ... ON CONFLICT DO UPDATE ... RETURNING statement is atomic
        (the conflicting row is locked), so two workers never get the same number."""
        number = self._f.scalar(
            """INSERT INTO case_counters (year, last_number) VALUES (@year, 1)
              ON CONFLICT (year) DO UPDATE SET last_number = case_counters.last_number + 1
              RETURNING last_number""", {"year": year})
        return self.format(year, int(number))

    @staticmethod
    def format(year: int, number: int) -> str:
        return f"BU-TC-{year}-{number:04d}"

    def insert(self, c: CaseRecord) -> None:
        self._f.execute(
            """INSERT INTO cases (case_id, bu_id, status, thread_subject, student_message_id, student_references, receipt_message_id)
              VALUES (@CaseId, @BuId, @Status, @ThreadSubject, @StudentMessageId, @StudentReferences, @ReceiptMessageId)""", c)

    def set_receipt_message_id(self, case_id: str, message_id: str) -> None:
        self._f.execute("UPDATE cases SET receipt_message_id = @messageId, updated_at = now() WHERE case_id = @caseId",
                        {"caseId": case_id, "messageId": message_id})

    def set_status(self, case_id: str, status: str) -> None:
        self._f.execute("UPDATE cases SET status = @status, updated_at = now() WHERE case_id = @caseId",
                        {"caseId": case_id, "status": status})

    def find(self, case_id: str) -> CaseRecord | None:
        row = self._f.query_one(
            """SELECT case_id AS CaseId, bu_id AS BuId, status AS Status, thread_subject AS ThreadSubject,
                     student_message_id AS StudentMessageId, student_references AS StudentReferences, receipt_message_id AS ReceiptMessageId, created_at AS CreatedAt
              FROM cases WHERE case_id = @caseId""", {"caseId": case_id})
        return None if row is None else map_row(CaseRecord, row)

    def get_owner_email(self, case_id: str) -> str | None:
        """The registered email of the student who owns the case, or None if there is no such case."""
        return self._f.scalar("SELECT s.email FROM cases c JOIN students s ON s.bu_id = c.bu_id WHERE c.case_id = @caseId", {"caseId": case_id})

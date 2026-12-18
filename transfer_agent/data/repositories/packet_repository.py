"""Port of PacketRepository.cs: the decision packets sent to evaluators and the evaluators of each department."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from transfer_agent.data.connection import SqlConnectionFactory, map_row, map_rows


@dataclass(frozen=True, slots=True)
class PacketRecord:
    packet_id: int
    case_id: str
    department: str
    evaluator_email: str
    evaluator_name: str | None
    version: int
    status: str
    sent_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class PacketItem:
    packet_id: int
    item_no: int
    course_id: int


@dataclass(frozen=True, slots=True)
class EvaluatorRow:
    department: str
    name: str
    email: str


_PACKET_SELECT = """SELECT packet_id AS PacketId, case_id AS CaseId, department AS Department, evaluator_email AS EvaluatorEmail, evaluator_name AS EvaluatorName, version AS Version, status AS Status, sent_at AS SentAt
              FROM evaluator_packets"""


class PacketRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_active_evaluators(self, department: str) -> list[EvaluatorRow]:
        return map_rows(EvaluatorRow, self._f.query(
            "SELECT department AS Department, name AS Name, email AS Email FROM evaluators WHERE active AND department = @department ORDER BY id",
            {"department": department}))

    def create(self, case_id: str, department: str, email: str, name: str | None, items: Sequence[tuple[int, int]]) -> PacketRecord:
        """A new packet for the same case, department and evaluator gets the next version; the earlier open ones stop being valid.
        ``items``: (item_no, course_id) pairs."""
        with self._f.transaction() as tx:
            version = 1 + int(tx.scalar(
                "SELECT COALESCE(MAX(version), 0) FROM evaluator_packets WHERE case_id = @caseId AND department = @department AND lower(evaluator_email) = lower(@email)",
                {"caseId": case_id, "department": department, "email": email}))
            tx.execute(
                "UPDATE evaluator_packets SET status = 'superseded' WHERE case_id = @caseId AND department = @department AND lower(evaluator_email) = lower(@email) AND status = 'open'",
                {"caseId": case_id, "department": department, "email": email})
            packet_id = int(tx.scalar(
                """INSERT INTO evaluator_packets (case_id, department, evaluator_email, evaluator_name, version)
              VALUES (@caseId, @department, @email, @name, @version) RETURNING packet_id""",
                {"caseId": case_id, "department": department, "email": email, "name": name, "version": version}))
            for item_no, course_id in items:
                tx.execute("INSERT INTO packet_items (packet_id, item_no, course_id) VALUES (@id, @itemNo, @courseId)",
                           {"id": packet_id, "itemNo": item_no, "courseId": course_id})
        return PacketRecord(packet_id, case_id, department, email, name, version, "open")

    def set_message_id(self, packet_id: int, message_id: str) -> None:
        self._f.execute("UPDATE evaluator_packets SET message_id = @messageId WHERE packet_id = @packetId", {"packetId": packet_id, "messageId": message_id})

    def delete_unsent(self, packet_id: int) -> None:
        """A packet that could not be sent is withdrawn, so its courses are offered again on the next run."""
        with self._f.transaction() as tx:
            tx.execute("DELETE FROM packet_items WHERE packet_id = @packetId", {"packetId": packet_id})
            tx.execute("DELETE FROM evaluator_packets WHERE packet_id = @packetId AND message_id IS NULL", {"packetId": packet_id})

    def get(self, packet_id: int) -> PacketRecord | None:
        row = self._f.query_one(_PACKET_SELECT + " WHERE packet_id = @packetId", {"packetId": packet_id})
        return None if row is None else map_row(PacketRecord, row)

    def get_by_case(self, case_id: str) -> list[PacketRecord]:
        return map_rows(PacketRecord, self._f.query(_PACKET_SELECT + " WHERE case_id = @caseId ORDER BY packet_id", {"caseId": case_id}))

    def get_items(self, packet_id: int) -> list[PacketItem]:
        return map_rows(PacketItem, self._f.query(
            "SELECT packet_id AS PacketId, item_no AS ItemNo, course_id AS CourseId FROM packet_items WHERE packet_id = @packetId ORDER BY item_no", {"packetId": packet_id}))

    def get_cases_ready_for_packet(self) -> list[str]:
        """Cases whose recommendations are ready but whose packet has not been sent yet."""
        return [r[0] for r in self._f.query_rows(
            "SELECT DISTINCT c.case_id FROM courses c JOIN cases k ON k.case_id = c.case_id WHERE c.status = 'MATCH_PROPOSED' AND k.status = 'READY_FOR_EVALUATOR'")]

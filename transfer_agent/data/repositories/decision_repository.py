"""Port of DecisionRepository.cs: evaluator decisions, proposed from a reply and final only after CONFIRM."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Sequence

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class ConfirmedDecision:
    course_id: int
    action: str
    bu_course: str | None
    credits: Decimal | None
    text: str | None
    confirmed_at: datetime | None
    approved_by: str


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    decision_id: int
    packet_id: int
    course_id: int
    item_no: int
    action: str
    bu_course: str | None
    credits: Decimal | None
    text: str | None
    source: str
    status: str


@dataclass(frozen=True, slots=True)
class ProposedDecision:
    course_id: int
    item_no: int
    action: str
    bu_course: str | None = None
    credits: Decimal | None = None
    text: str | None = None


class DecisionRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def save_proposed(self, packet_id: int, decisions: Sequence[Any], source: str, message_id: str) -> None:
        """``decisions``: ProposedDecision objects or (course_id, item_no, action, bu_course, credits, text) tuples."""
        with self._f.transaction() as tx:
            for raw in decisions:
                d = raw if isinstance(raw, ProposedDecision) else ProposedDecision(*raw)
                tx.execute("UPDATE evaluator_decisions SET status = 'superseded' WHERE packet_id = @packetId AND item_no = @ItemNo AND status = 'proposed'",
                           {"packetId": packet_id, "ItemNo": d.item_no})
                tx.execute(
                    """INSERT INTO evaluator_decisions (packet_id, course_id, item_no, action, bu_course, credits, text, source, message_id)
                  VALUES (@packetId, @CourseId, @ItemNo, @Action, @BuCourse, @Credits, @Text, @source, @messageId)""",
                    {"packetId": packet_id, "CourseId": d.course_id, "ItemNo": d.item_no, "Action": d.action, "BuCourse": d.bu_course,
                     "Credits": d.credits, "Text": d.text, "source": source, "messageId": message_id})

    def get(self, packet_id: int, status: str) -> list[DecisionRecord]:
        return map_rows(DecisionRecord, self._f.query(
            """SELECT decision_id AS DecisionId, packet_id AS PacketId, course_id AS CourseId, item_no AS ItemNo, action AS Action, bu_course AS BuCourse, credits AS Credits, text AS Text, source AS Source, status AS Status
              FROM evaluator_decisions WHERE packet_id = @packetId AND status = @status ORDER BY item_no""", {"packetId": packet_id, "status": status}))

    def confirm(self, packet_id: int) -> None:
        self._f.execute("UPDATE evaluator_decisions SET status = 'confirmed', confirmed_at = now() WHERE packet_id = @packetId AND status = 'proposed'",
                        {"packetId": packet_id})

    def mark_packet_decided(self, packet_id: int) -> None:
        self._f.execute("UPDATE evaluator_packets SET status = 'decided', decided_at = now() WHERE packet_id = @packetId", {"packetId": packet_id})

    def get_confirmed_by_case(self, case_id: str) -> list[ConfirmedDecision]:
        """The confirmed decision of every course of a case, with who made it (for the status email and the posting list)."""
        return map_rows(ConfirmedDecision, self._f.query(
            """SELECT d.course_id AS CourseId, d.action AS Action, d.bu_course AS BuCourse, d.credits AS Credits, d.text AS Text, d.confirmed_at AS ConfirmedAt, p.evaluator_email AS ApprovedBy
              FROM evaluator_decisions d JOIN evaluator_packets p ON p.packet_id = d.packet_id
              WHERE p.case_id = @caseId AND d.status = 'confirmed' ORDER BY d.decision_id""", {"caseId": case_id}))

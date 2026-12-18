"""Port of AlertRepositories.cs: StaffAlertRepository and PacketReminderRepository."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class HumanReviewCase:
    case_id: str
    student_name: str | None
    waiting_syllabi: int


@dataclass(frozen=True, slots=True)
class RowInReview:
    case_id: str
    student_name: str | None
    code: str | None
    title: str | None
    term: str | None
    reasons_json: str | None
    format_id: int | None
    calendar: str | None


@dataclass(frozen=True, slots=True)
class QuarantinedMessage:
    kind: str
    sender: str | None
    subject: str | None
    outcome: str | None


class StaffAlertRepository:
    """The issues staff have been told about (staff_alerts): one row per issue, so nothing is emailed twice."""

    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def try_record(self, kind: str, case_id: str | None, reason: str) -> bool:
        """True if this issue is new (and is now recorded); false if staff were already told."""
        # UNIQUE (kind): a duplicate inserts nothing (rowcount 0) instead of raising
        inserted = self._f.execute(
            "INSERT INTO staff_alerts (kind, case_id, reason) VALUES (@kind, @caseId, @reason) ON CONFLICT DO NOTHING",
            {"kind": kind, "caseId": case_id, "reason": reason[:1000] if len(reason) > 1000 else reason})
        return inserted > 0

    def mark_emailed(self, kind: str) -> None:
        self._f.execute("UPDATE staff_alerts SET emailed_at = now() WHERE kind = @kind", {"kind": kind})

    def get_new_human_review(self) -> list[HumanReviewCase]:
        return map_rows(HumanReviewCase, self._f.query(
            """SELECT k.case_id AS CaseId, s.name AS StudentName,
                     (SELECT COUNT(*) FROM syllabus_requests r WHERE r.case_id = k.case_id AND r.status = 'requested' AND r.reminders_sent >= 3) AS WaitingSyllabi
              FROM cases k LEFT JOIN students s ON s.bu_id = k.bu_id
              WHERE k.status = 'HUMAN_REVIEW' AND NOT EXISTS (SELECT 1 FROM staff_alerts a WHERE a.kind = 'human_review:' || k.case_id)
              ORDER BY k.case_id"""))

    def get_new_rows_in_review(self) -> list[RowInReview]:
        """Courses the rules or the checks held for a person (rule_outcome needs_review) in cases that are still moving and whose staff were not yet told."""
        return map_rows(RowInReview, self._f.query(
            """SELECT c.case_id AS CaseId, s.name AS StudentName, c.code AS Code, c.title AS Title, c.term AS Term, c.rule_reasons_json AS ReasonsJson,
                     c.format_id AS FormatId, c.calendar AS Calendar
              FROM courses c JOIN cases k ON k.case_id = c.case_id LEFT JOIN students s ON s.bu_id = k.bu_id
              WHERE c.rule_outcome = 'needs_review' AND c.status = 'PARSED' AND k.status NOT IN ('HUMAN_REVIEW', 'CLOSED')
                AND NOT EXISTS (SELECT 1 FROM staff_alerts a WHERE a.kind = 'rows_review:' || c.case_id)
              ORDER BY c.case_id, c.course_id"""))

    def get_new_quarantined(self) -> list[QuarantinedMessage]:
        return map_rows(QuarantinedMessage, self._f.query(
            """SELECT 'quarantine:' || upper(encode(sha256(convert_to(p.message_id::text, 'UTF8')), 'hex')) AS Kind, p.sender AS Sender, p.subject AS Subject, p.outcome AS Outcome
              FROM processed_messages p
              WHERE p.status = 'done' AND p.routed_to ILIKE '%Quarantine'
                AND NOT EXISTS (SELECT 1 FROM staff_alerts a WHERE a.kind = 'quarantine:' || upper(encode(sha256(convert_to(p.message_id::text, 'UTF8')), 'hex')))
              ORDER BY p.claimed_at"""))


@dataclass(frozen=True, slots=True)
class UnansweredPacket:
    packet_id: int
    case_id: str
    department: str
    evaluator_email: str
    evaluator_name: str | None
    version: int
    message_id: str
    sent_at: datetime
    student_name: str | None
    total_items: int
    reminders_done: int


@dataclass(frozen=True, slots=True)
class WaitingItem:
    item_no: int
    code: str | None
    title: str | None


class PacketReminderRepository:
    """Evaluator packets that still have a course waiting for a decision, and which reminders they have had (packet_reminders)."""

    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_unanswered(self) -> list[UnansweredPacket]:
        return map_rows(UnansweredPacket, self._f.query(
            """SELECT p.packet_id AS PacketId, p.case_id AS CaseId, p.department AS Department, p.evaluator_email AS EvaluatorEmail, p.evaluator_name AS EvaluatorName,
                     p.version AS Version, p.message_id AS MessageId, p.sent_at AS SentAt, s.name AS StudentName,
                     (SELECT COUNT(*) FROM packet_items i WHERE i.packet_id = p.packet_id) AS TotalItems,
                     COALESCE((SELECT MAX(r.stage) FROM packet_reminders r WHERE r.packet_id = p.packet_id), 0) AS RemindersDone
              FROM evaluator_packets p JOIN cases k ON k.case_id = p.case_id LEFT JOIN students s ON s.bu_id = k.bu_id
              WHERE p.status = 'open' AND p.message_id IS NOT NULL
                AND EXISTS (SELECT 1 FROM packet_items i JOIN courses c ON c.course_id = i.course_id WHERE i.packet_id = p.packet_id AND c.status = 'WITH_EVALUATOR')
              ORDER BY p.packet_id"""))

    def get_waiting_items(self, packet_id: int) -> list[WaitingItem]:
        return map_rows(WaitingItem, self._f.query(
            """SELECT i.item_no AS ItemNo, c.code AS Code, c.title AS Title FROM packet_items i JOIN courses c ON c.course_id = i.course_id
              WHERE i.packet_id = @packetId AND c.status = 'WITH_EVALUATOR' ORDER BY i.item_no""", {"packetId": packet_id}))

    def record(self, packet_id: int, stage: int) -> None:
        self._f.execute(
            "INSERT INTO packet_reminders (packet_id, stage) VALUES (@packetId, @stage) ON CONFLICT (packet_id, stage) DO NOTHING",
            {"packetId": packet_id, "stage": stage})

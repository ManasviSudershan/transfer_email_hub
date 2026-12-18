"""Port of MetricsRepository.cs: the numbers behind the metrics page. Every query can be limited to some cases."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class UsageTotal:
    agent: str
    calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int


@dataclass(frozen=True, slots=True)
class CaseUsage:
    case_id: str
    agent: str
    calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int


@dataclass(frozen=True, slots=True)
class StepCount:
    step: str
    count: int
    saved_llm_calls: int


@dataclass(frozen=True, slots=True)
class SourceCount:
    source: str
    count: int


@dataclass(frozen=True, slots=True)
class CourseTimeline:
    """One course that had to be asked about (a "maybe"), with every moment on its way to the student being told."""
    course_id: int
    case_id: str
    code: str
    flagged_at: datetime
    requested_at: datetime | None
    received_at: datetime | None
    packet_sent_at: datetime | None
    decided_at: datetime | None
    told_at: datetime | None
    status: str


@dataclass(frozen=True, slots=True)
class ReceiptLatency:
    case_id: str
    picked_up_at: datetime
    receipt_sent_at: datetime


def _scope(case_ids: Iterable[str] | None) -> dict:
    """``None`` means all cases (@all = 1); otherwise the ids ("-" stands in for an empty list so the IN list is never empty)."""
    ids = list(case_ids) if case_ids is not None else []
    return {"all": 1 if case_ids is None else 0, "ids": ids if ids else ["-"]}


class MetricsRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_case_counts(self, case_ids: Iterable[str] | None) -> list[tuple[str, int]]:
        rows = self._f.query_rows("SELECT status, COUNT(*) FROM cases WHERE (@all = 1 OR case_id IN @ids) GROUP BY status ORDER BY status", _scope(case_ids))
        return [(r[0], int(r[1])) for r in rows]

    def get_usage_by_case(self, case_ids: Iterable[str] | None) -> list[CaseUsage]:
        return map_rows(CaseUsage, self._f.query(
            """SELECT case_id AS CaseId, agent AS Agent, COUNT(*) AS Calls, CAST(SUM(input_tokens) AS BIGINT) AS InputTokens, CAST(SUM(output_tokens) AS BIGINT) AS OutputTokens, CAST(SUM(cached_tokens) AS BIGINT) AS CachedTokens
              FROM llm_usage WHERE case_id IS NOT NULL AND (@all = 1 OR case_id IN @ids) GROUP BY case_id, agent""", _scope(case_ids)))

    def get_reuse_steps(self, case_ids: Iterable[str] | None) -> list[StepCount]:
        return map_rows(StepCount, self._f.query(
            "SELECT step AS Step, COUNT(*) AS Count, CAST(SUM(CAST(saved_llm_call AS INT)) AS BIGINT) AS SavedLlmCalls FROM reuse_log WHERE (@all = 1 OR case_id IN @ids) GROUP BY step", _scope(case_ids)))

    def get_match_sources(self, case_ids: Iterable[str] | None) -> list[SourceCount]:
        return map_rows(SourceCount, self._f.query(
            "SELECT source AS Source, COUNT(*) AS Count FROM course_matches WHERE (@all = 1 OR case_id IN @ids) GROUP BY source", _scope(case_ids)))

    def count_courses(self, case_ids: Iterable[str] | None) -> int:
        return int(self._f.scalar("SELECT COUNT(*) FROM courses WHERE (@all = 1 OR case_id IN @ids)", _scope(case_ids)))

    def get_timelines(self, case_ids: Iterable[str] | None) -> list[CourseTimeline]:
        return map_rows(CourseTimeline, self._f.query(
            """SELECT c.course_id AS CourseId, c.case_id AS CaseId, c.code AS Code, c.created_at AS FlaggedAt,
                     r.requested_at AS RequestedAt, r.received_at AS ReceivedAt,
                     (SELECT MIN(p.sent_at) FROM packet_items i JOIN evaluator_packets p ON p.packet_id = i.packet_id WHERE i.course_id = c.course_id) AS PacketSentAt,
                     d.decided_at AS DecidedAt,
                     (SELECT MIN(n.sent_at) FROM status_notifications n WHERE n.case_id = c.case_id AND d.decided_at IS NOT NULL AND n.sent_at >= d.decided_at) AS ToldAt,
                     c.status AS Status
              FROM courses c
              JOIN syllabus_requests r ON r.course_id = c.course_id
              LEFT JOIN (SELECT course_id, MIN(confirmed_at) AS decided_at FROM evaluator_decisions WHERE status = 'confirmed' GROUP BY course_id) d ON d.course_id = c.course_id
              WHERE (@all = 1 OR c.case_id IN @ids) ORDER BY c.case_id, c.course_id""", _scope(case_ids)))

    def get_receipt_latencies(self, case_ids: Iterable[str] | None) -> list[ReceiptLatency]:
        return map_rows(ReceiptLatency, self._f.query(
            """SELECT o.case_id AS CaseId, MIN(m.claimed_at) AS PickedUpAt, MIN(o.sent_at) AS ReceiptSentAt
              FROM outbound_log o JOIN processed_messages m ON m.case_id = o.case_id
              WHERE o.kind = 'receipt' AND NOT o.blocked AND (@all = 1 OR o.case_id IN @ids) GROUP BY o.case_id""", _scope(case_ids)))

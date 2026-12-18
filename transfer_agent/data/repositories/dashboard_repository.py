"""Port of DashboardRepository.cs. Only case ids, course codes and statuses leave the database here: never a student's name, id or email."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from transfer_agent.data.connection import SqlConnectionFactory, map_row, map_rows


@dataclass(frozen=True, slots=True)
class OpenCaseTerm:
    case_id: str
    start_term: str | None
    status: str


@dataclass(frozen=True, slots=True)
class UsageByModel:
    agent: str
    model: str | None
    calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    avg_ms: float
    max_ms: int


@dataclass(frozen=True, slots=True)
class RecentCall:
    at: datetime
    case_id: str | None
    agent: str
    model: str | None
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    elapsed_ms: int | None


@dataclass(frozen=True, slots=True)
class MatchResolution:
    equivalency: int
    reused: int
    new_run: int


@dataclass(frozen=True, slots=True)
class CaseListRow:
    case_id: str
    status: str
    created: datetime
    updated: datetime
    courses: int


@dataclass(frozen=True, slots=True)
class CourseListRow:
    case_id: str
    code: str | None
    title: str | None
    status: str
    blocked: bool


class DashboardRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_cases(self) -> list[CaseListRow]:
        return map_rows(CaseListRow, self._f.query(
            """SELECT k.case_id AS CaseId, k.status AS Status, k.created_at AS Created, k.updated_at AS Updated, (SELECT COUNT(*) FROM courses c WHERE c.case_id = k.case_id) AS Courses
              FROM cases k ORDER BY k.case_id DESC"""))

    def get_courses(self) -> list[CourseListRow]:
        """A course held back by a program rule is a MAYBE whose official mapping was blocked."""
        return map_rows(CourseListRow, self._f.query(
            """SELECT c.case_id AS CaseId, c.code AS Code, c.title AS Title, c.status AS Status, CASE WHEN c.match_source = 'official-blocked' THEN true ELSE false END AS Blocked
              FROM courses c ORDER BY c.case_id DESC, c.row_no"""))

    def get_open_case_terms(self) -> list[OpenCaseTerm]:
        return map_rows(OpenCaseTerm, self._f.query(
            "SELECT k.case_id AS CaseId, s.start_term AS StartTerm, k.status AS Status FROM cases k JOIN students s ON s.bu_id = k.bu_id WHERE k.status <> 'CLOSED'"))

    def get_match_resolution(self) -> MatchResolution:
        """How each course match was resolved: an approved BU equivalency, an earlier model answer reused from the cache, or a new model run."""
        row = self._f.query_one(
            """SELECT (SELECT COUNT(*) FROM courses WHERE match_source = 'official') AS Equivalency,
                     (SELECT COUNT(*) FROM course_matches WHERE source = 'cache') AS Reused,
                     (SELECT COUNT(*) FROM course_matches WHERE source = 'ai') AS NewRun""")
        assert row is not None
        return map_row(MatchResolution, row)

    def get_usage_by_model(self) -> list[UsageByModel]:
        """Model usage per agent and model (every call is recorded in llm_usage with its tokens and time)."""
        return map_rows(UsageByModel, self._f.query(
            """SELECT agent AS Agent, model AS Model, COUNT(*) AS Calls, CAST(SUM(input_tokens) AS BIGINT) AS InputTokens, CAST(SUM(output_tokens) AS BIGINT) AS OutputTokens,
                     CAST(SUM(cached_tokens) AS BIGINT) AS CachedTokens, COALESCE(AVG(CAST(elapsed_ms AS DOUBLE PRECISION)), 0) AS AvgMs, COALESCE(MAX(elapsed_ms), 0) AS MaxMs
              FROM llm_usage GROUP BY agent, model ORDER BY agent"""))

    def get_recent_calls(self, count: int) -> list[RecentCall]:
        """The latest model calls. The free-text note (a file name or course code) is deliberately not selected: a file name can carry a student's name."""
        return map_rows(RecentCall, self._f.query(
            """SELECT created_at AS "at", case_id AS CaseId, agent AS Agent, model AS Model, input_tokens AS InputTokens, output_tokens AS OutputTokens,
                     cached_tokens AS CachedTokens, elapsed_ms AS ElapsedMs FROM llm_usage ORDER BY usage_id DESC LIMIT @count""", {"count": count}))

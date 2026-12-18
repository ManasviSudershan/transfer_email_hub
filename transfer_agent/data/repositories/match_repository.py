"""Port of MatchRepository.cs: stored recommendations (course_matches) and the cache of model answers (match_cache)."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class CourseMatchRecord:
    case_id: str
    course_id: int
    kind: str
    bu_course: str | None
    closest_course: str | None
    combined_with: str | None
    confidence: str
    summary: str | None
    decision_json: str
    candidates_json: str | None
    source: str
    syllabus_sha: str | None
    catalog_version: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cached_tokens: int | None


class MatchRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def save(self, r: CourseMatchRecord) -> None:
        with self._f.transaction() as tx:
            tx.execute("DELETE FROM course_matches WHERE course_id = @CourseId", r)
            tx.execute(
                """INSERT INTO course_matches (case_id, course_id, kind, bu_course, closest_course, combined_with, confidence, summary, decision_json, candidates_json,
                                         source, syllabus_sha, catalog_version, model, input_tokens, output_tokens, cached_tokens)
              VALUES (@CaseId, @CourseId, @Kind, @BuCourse, @ClosestCourse, @CombinedWith, @Confidence, @Summary, @DecisionJson, @CandidatesJson,
                      @Source, @SyllabusSha, @CatalogVersion, @Model, @InputTokens, @OutputTokens, @CachedTokens)""", r)

    def get_by_case(self, case_id: str) -> list[CourseMatchRecord]:
        return map_rows(CourseMatchRecord, self._f.query(
            """SELECT case_id AS CaseId, course_id AS CourseId, kind AS Kind, bu_course AS BuCourse, closest_course AS ClosestCourse, combined_with AS CombinedWith,
                     confidence AS Confidence, summary AS Summary, decision_json AS DecisionJson, candidates_json AS CandidatesJson, source AS Source,
                     syllabus_sha AS SyllabusSha, catalog_version AS CatalogVersion, model AS Model, input_tokens AS InputTokens, output_tokens AS OutputTokens, cached_tokens AS CachedTokens
              FROM course_matches WHERE case_id = @caseId ORDER BY course_id""", {"caseId": case_id}))

    def get_cached(self, key: str) -> str | None:
        with self._f.session() as s:
            json = s.scalar("SELECT result_json FROM match_cache WHERE cache_key = @key", {"key": key})
            if json is not None:
                s.execute("UPDATE match_cache SET hits = hits + 1 WHERE cache_key = @key", {"key": key})
            return json

    def save_cache(self, key: str, json: str, model: str | None) -> None:
        self._f.execute(
            "INSERT INTO match_cache (cache_key, result_json, model) VALUES (@key, @json, @model) ON CONFLICT (cache_key) DO NOTHING",
            {"key": key, "json": json, "model": model})

"""Port of InfoAnswerRepository.cs: what the student said in answer to an evaluator's question, kept with the course."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class InfoAnswer:
    course_id: int
    text: str | None
    created_at: datetime


class InfoAnswerRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def add(self, case_id: str, course_id: int, message_id: str, text: str | None) -> None:
        self._f.execute("INSERT INTO info_answers (case_id, course_id, message_id, text) VALUES (@caseId, @courseId, @messageId, @text)",
                        {"caseId": case_id, "courseId": course_id, "messageId": message_id,
                         "text": text[:4000] if text is not None and len(text) > 4000 else text})

    def get_by_case(self, case_id: str) -> list[InfoAnswer]:
        return map_rows(InfoAnswer, self._f.query(
            "SELECT course_id AS CourseId, text AS Text, created_at AS CreatedAt FROM info_answers WHERE case_id = @caseId ORDER BY answer_id", {"caseId": case_id}))

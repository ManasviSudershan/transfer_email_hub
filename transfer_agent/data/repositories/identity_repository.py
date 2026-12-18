"""Port of IdentityRepository.cs: looks a sender up in the students and evaluators tables."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_row


@dataclass(frozen=True, slots=True)
class SenderIdentity:
    is_student: bool
    is_evaluator: bool
    bu_id: str | None = None
    name: str | None = None
    start_term: str | None = None
    email: str | None = None
    program: str | None = None


@dataclass(frozen=True, slots=True)
class StudentRow:
    bu_id: str
    name: str
    start_term: str | None
    email: str
    program: str | None


class IdentityRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def find_by_bu_id(self, bu_id: str) -> SenderIdentity | None:
        row = self._f.query_one(
            "SELECT bu_id AS BuId, name AS Name, start_term AS StartTerm, email AS Email, program AS Program FROM students WHERE bu_id = @buId", {"buId": bu_id})
        if row is None:
            return None
        s = map_row(StudentRow, row)
        return SenderIdentity(True, False, s.bu_id, s.name, s.start_term, s.email, s.program)

    def find(self, email: str) -> SenderIdentity:
        address = email.strip().lower()
        with self._f.session() as s:
            row = s.query_one(
                "SELECT bu_id AS BuId, name AS Name, start_term AS StartTerm, email AS Email, program AS Program FROM students WHERE lower(email) = @address AND active = true",
                {"address": address})
            is_evaluator = int(s.scalar("SELECT COUNT(*) FROM evaluators WHERE lower(email) = @address AND active = true", {"address": address})) > 0
        student = None if row is None else map_row(StudentRow, row)
        return SenderIdentity(student is not None, is_evaluator,
                              student.bu_id if student else None, student.name if student else None, student.start_term if student else None,
                              student.email if student else None, student.program if student else None)

"""Port of LoginRepository.cs: the one-time sign-in codes of the web portal (only a keyed hash of a code is stored)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from transfer_agent.data.connection import SqlConnectionFactory, map_row


@dataclass(frozen=True, slots=True)
class LoginCode:
    code_id: int
    code_hash: str
    expires_at: datetime
    attempts: int
    used_at: datetime | None


class LoginRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def create(self, role: str, subject: str, code_hash: str, expires_at: datetime) -> None:
        with self._f.session() as s:
            s.execute("DELETE FROM login_codes WHERE created_at < now() - interval '1 day'")
            s.execute("INSERT INTO login_codes (role, subject, code_hash, expires_at) VALUES (@role, @subject, @codeHash, @expiresAt)",
                      {"role": role, "subject": subject, "codeHash": code_hash, "expiresAt": expires_at})

    def count_since(self, role: str, subject: str, since: datetime) -> int:
        return int(self._f.scalar("SELECT COUNT(*) FROM login_codes WHERE role = @role AND lower(subject) = lower(@subject) AND created_at >= @since",
                                  {"role": role, "subject": subject, "since": since}))

    def get_latest(self, role: str, subject: str) -> LoginCode | None:
        row = self._f.query_one(
            """SELECT code_id AS CodeId, code_hash AS CodeHash, expires_at AS ExpiresAt, attempts AS Attempts, used_at AS UsedAt
              FROM login_codes WHERE role = @role AND lower(subject) = lower(@subject) ORDER BY code_id DESC LIMIT 1""", {"role": role, "subject": subject})
        return None if row is None else map_row(LoginCode, row)

    def add_attempt(self, code_id: int) -> None:
        self._f.execute("UPDATE login_codes SET attempts = attempts + 1 WHERE code_id = @codeId", {"codeId": code_id})

    def mark_used(self, code_id: int) -> None:
        self._f.execute("UPDATE login_codes SET used_at = now() WHERE code_id = @codeId", {"codeId": code_id})

    def get_student_case_ids(self, bu_id: str) -> list[str]:
        """Only this student's cases: the portal never takes a case id from the browser."""
        return [r[0] for r in self._f.query_rows("SELECT case_id FROM cases WHERE lower(bu_id) = lower(@buId) ORDER BY case_id DESC", {"buId": bu_id})]

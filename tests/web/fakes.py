"""In-memory stand-ins for the repositories and services the web layer uses (no database, no mail)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from transfer_agent.domain.clock import Clock
from transfer_agent.data.repositories.email_template_repository import EmailTemplate
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.data.repositories.login_repository import LoginCode
from transfer_agent.data.repositories.rules_config_repository import RuleSettingRow

NOW = datetime(2099, 3, 1, 12, 0, tzinfo=timezone.utc)   # far future: browsers/httpx drop cookies that are already expired


class MutableClock(Clock):
    def __init__(self, now: datetime = NOW) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current

    def advance(self, **kw) -> None:
        self.current += timedelta(**kw)


class FakeOptions:
    def __init__(self, key: str = "k" * 32) -> None:
        self._key = key

    def key(self) -> bytes:
        return self._key.encode()


class FakeLogins:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def create(self, role, subject, code_hash, expires_at):
        self.rows.append({"id": len(self.rows) + 1, "role": role, "subject": subject, "hash": code_hash, "expires": expires_at,
                          "attempts": 0, "used": None, "created": NOW})

    def count_since(self, role, subject, since):
        return sum(1 for r in self.rows if r["role"] == role and r["subject"] == subject and r["created"] >= since)

    def get_latest(self, role, subject):
        rs = [r for r in self.rows if r["role"] == role and r["subject"] == subject]
        if not rs:
            return None
        r = rs[-1]
        return LoginCode(r["id"], r["hash"], r["expires"], r["attempts"], r["used"])

    def add_attempt(self, code_id):
        self.rows[code_id - 1]["attempts"] += 1

    def mark_used(self, code_id):
        self.rows[code_id - 1]["used"] = NOW

    def get_student_case_ids(self, bu_id):
        return ["TC-2026-0001"] if bu_id == "U1234" else []


class FakeIdentities:
    def __init__(self) -> None:
        self.student = SenderIdentity(True, False, "U1234", "Jordan Lee", "Fall 2026", "jordan@example.org", "CAS Computer Science")

    def find(self, email):
        return self.student if email.lower() == self.student.email else SenderIdentity(False, False)

    def find_by_bu_id(self, bu_id):
        return self.student if bu_id == self.student.bu_id else None


class FakeRules:
    def __init__(self, **settings: str) -> None:
        self.settings = {"admin.emails": "Staff@BU.example; other@bu.example", "staff.posting_email": "posting@bu.example", **settings}

    def get_all(self):
        return [RuleSettingRow(k, v, True, None, None) for k, v in self.settings.items()]

    def load(self):
        from transfer_agent.domain.rules.rules_config import from_settings
        return from_settings([(k, v, True) for k, v in self.settings.items()])


class FakeTemplates:
    def get(self, key):
        assert key == "login_code"
        return EmailTemplate(key, "Your code", "Code {{ code }} valid {{ minutes }} minutes", None)


@dataclass
class FakeSender:
    sent: list = field(default_factory=list)
    allow: bool = True

    def send(self, message, kind, case_id=None):
        self.sent.append((message, kind, case_id))
        return SimpleNamespace(sent=self.allow, message_id="id", blocked_reason=None if self.allow else "blocked")

    def last_code(self) -> str:
        return self.sent[-1][0].text_body.split()[1]


class FakeConn:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    def cursor(self):
        return self

    def execute(self, sql):
        assert sql == "SELECT DB_NAME()"

    def fetchone(self):
        return ("credittransfer",)

    def close(self):
        pass


class FakeSql:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def open(self):
        if self.fail:
            raise ConnectionError("down")
        return FakeConn(False)


class FakeDashboard:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def data(self):
        if self.fail:
            raise RuntimeError("boom")
        return {"generatedUtc": NOW, "cases": {"total": 1}}

    def metrics(self):
        return {"totals": {"costUsd": Decimal("0.0123")}}

    def list(self, kind, bucket):
        from transfer_agent.web.dashboard import DashboardList
        return DashboardList("All cases", ["Case"], [["TC-1"]]) if (kind, bucket) == ("cases", "all") else None


class FakePortal:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def data(self, bu_id):
        self.asked.append(bu_id)
        return {"student": {"firstName": "Jordan"}, "cases": []}

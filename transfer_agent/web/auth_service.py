"""Port of AuthService.cs: sign-in for the web portal, for staff ("admin") and students, without passwords.

A six-digit code is emailed to the address on record, works once for a few minutes and allows five wrong tries. Whether an address is
registered is never revealed. Only a keyed hash of a code is stored. A sign-in is a signed, expiring cookie value (no server state).
Staff are the addresses in rule_settings 'admin.emails' (and 'staff.posting_email'); students are found in the roster by BU id or email,
and the code goes to the address on record, never to one typed in.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from transfer_agent.domain.clock import Clock
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage

log = logging.getLogger(__name__)

STUDENT = "student"
ADMIN = "admin"
MAX_ATTEMPTS = 5
MAX_CODES_PER_HOUR = 5

_INT = re.compile(r"^\s*[+-]?[0-9]+\s*$")


@dataclass(frozen=True, slots=True)
class Session:
    role: str
    subject: str
    name: str
    expires: datetime


@dataclass(frozen=True, slots=True)
class _Account:
    subject: str
    name: str
    email: str


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii").rstrip("=").replace("+", "-").replace("/", "_")


def _from_b64(s: str) -> bytes:
    s = s.replace("-", "+").replace("_", "/")
    s += "=" * ((4 - len(s) % 4) % 4)
    return base64.b64decode(s, validate=True)


def _try_int(value: str | None) -> int | None:
    return int(value) if value is not None and _INT.match(value) else None


class AuthService:
    Student = STUDENT
    Admin = ADMIN

    def __init__(self, logins, identities, rules, templates, sender, options, clock: Clock | None = None) -> None:
        self._logins = logins
        self._identities = identities
        self._rules = rules
        self._templates = templates
        self._sender = sender
        self._options = options          # DecisionOptions: only .key() is used
        self._clock = clock or Clock()

    def _resolve(self, role: str, identifier: str | None) -> _Account | None:
        ident = (identifier or "").strip()
        if len(ident) == 0 or len(ident) > 254:
            return None
        if role == ADMIN:
            settings = {r.key: r.value for r in self._rules.get_all()}
            joined = f"{settings.get('admin.emails') or ''},{settings.get('staff.posting_email') or ''}"
            allowed = {a.strip().lower() for a in re.split(r"[,;]", joined) if a.strip()}
            email = ident.lower()
            return _Account(email, email, email) if email in allowed else None
        if role == STUDENT:
            found = self._identities.find(ident) if "@" in ident else self._identities.find_by_bu_id(ident)
            if found is not None and found.is_student and found.bu_id is not None and found.email is not None:
                return _Account(found.bu_id, found.name or found.bu_id, found.email)
            return None
        return None

    def _key(self) -> bytes:
        return self._options.key()

    def _hash(self, role: str, subject: str, code: str) -> str:
        return hmac.new(self._key(), f"login|{role}|{subject}|{code}".encode("utf-8"), hashlib.sha256).hexdigest().lower()

    def _times(self) -> tuple[int, int]:
        s = {r.key: r.value for r in self._rules.get_all()}
        m = _try_int(s.get("web.login_code_minutes"))
        h = _try_int(s.get("web.session_hours"))
        return (m if m is not None and 0 < m <= 60 else 10, h if h is not None and 0 < h <= 24 else 8)

    def request_code(self, role: str, identifier: str) -> None:
        """Always completes the same way, whether or not the address is registered, so the page cannot be used to find out who is."""
        try:
            account = self._resolve(role, identifier)
            if account is None:
                return
            now = self._clock.now()
            if self._logins.count_since(role, account.subject, now - timedelta(hours=1)) >= MAX_CODES_PER_HOUR:
                log.warning("Too many sign-in codes for a %s account; not sending another.", role)
                return
            minutes, _ = self._times()
            code = f"{secrets.randbelow(1_000_000):06d}"
            self._logins.create(role, account.subject, self._hash(role, account.subject, code), now + timedelta(minutes=minutes))
            template = self._templates.get("login_code")
            rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template,
                                                {"code": code, "minutes": minutes})
            result = self._sender.send(OutboundMessage(account.email, rendered.subject, rendered.text, rendered.html), "login_code", None)
            if not result.sent:
                log.warning("Sign-in code not sent: %s", result.blocked_reason)
        except Exception:
            log.exception("Sign-in code request failed.")

    def verify(self, role: str, identifier: str, code: str) -> Session | None:
        digits = "".join(ch for ch in (code or "") if unicodedata.category(ch) == "Nd")
        if len(digits) != 6:
            return None
        account = self._resolve(role, identifier)
        if account is None:
            return None
        latest = self._logins.get_latest(role, account.subject)
        now = self._clock.now()
        if latest is None or latest.used_at is not None or latest.expires_at < now or latest.attempts >= MAX_ATTEMPTS:
            return None

        self._logins.add_attempt(latest.code_id)   # counted before the comparison, so a wrong guess always uses up a try
        given = self._hash(role, account.subject, digits).encode("ascii", "replace")
        stored = (latest.code_hash or "").strip().encode("ascii", "replace")
        if not hmac.compare_digest(given, stored):
            return None

        self._logins.mark_used(latest.code_id)
        _, hours = self._times()
        return Session(role, account.subject, account.name, now + timedelta(hours=hours))

    # ---- the signed cookie value: base64url(json).base64url(HMAC-SHA256)
    def create_token(self, s: Session) -> str:
        expires = s.expires if s.expires.tzinfo else s.expires.replace(tzinfo=timezone.utc)
        payload = _b64(json.dumps({"r": s.role, "s": s.subject, "n": s.name, "e": int(expires.timestamp())}, separators=(",", ":")).encode("utf-8"))
        return payload + "." + _b64(hmac.new(self._key(), ("session|" + payload).encode("utf-8"), hashlib.sha256).digest())

    def read_token(self, token: str | None) -> Session | None:
        try:
            if not token or len(token) > 1500:
                return None
            parts = token.split(".")
            if len(parts) != 2:
                return None
            expected = hmac.new(self._key(), ("session|" + parts[0]).encode("utf-8"), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _from_b64(parts[1])):
                return None
            root = json.loads(_from_b64(parts[0]))
            expires = datetime.fromtimestamp(int(root["e"]), timezone.utc)
            if expires < self._clock.now():
                return None
            role = root["r"]
            subject, name = root["s"], root["n"]
            if not isinstance(role, str) or not (subject is None or isinstance(subject, str)) or not (name is None or isinstance(name, str)):
                return None
            return Session(role, subject or "", name or "", expires) if role in (STUDENT, ADMIN) else None
        except (ValueError, KeyError, TypeError, RuntimeError, OverflowError, OSError):
            return None


class RateLimiter:
    """A small per-address limit on how often the sign-in endpoints may be called (kept in memory: it only slows guessing and mail
    bombing, it does not replace the code limits above)."""

    def __init__(self, max: int, window: timedelta, now: Callable[[], float] = time.monotonic) -> None:
        self._max = max
        self._window = window.total_seconds()
        self._now = now
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._now()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > self._window:
                q.popleft()
            if len(q) >= self._max:
                return False
            q.append(now)
            return True

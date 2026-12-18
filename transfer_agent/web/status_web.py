"""Port of StatusWeb.cs: the web face of a deployed worker.

The system is email-first; the web adds two signed-in views: the staff dashboard (where every case and course stands, and what the AI
work used and cost) and the student portal (a student's own courses and results). Both sign in with an emailed one-time code
(auth_service). Without a sign-in the only things served are the page itself and "/health" for the host and the pipeline. Off unless
Web:Enabled is true (local runs and the tests never start it).
The URL comes from ASPNETCORE_URLS or PORT (what App Service sets) or Web:Url, default http://0.0.0.0:8080.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import Response

from transfer_agent.web.auth_service import ADMIN, STUDENT, AuthService, RateLimiter
from transfer_agent.web.portal_page import HTML as PORTAL_HTML

log = logging.getLogger(__name__)

COOKIE = "bu_session"
PORTAL_HEADER = "bu-portal"
VERSION = "1.0"
BASE = "/BUCreditTransfer"
DEFAULT_URL = "http://0.0.0.0:8080"


class LoopHealth:
    """What the mail loop is doing, for the health check. Written by the loops, read by the web endpoint."""

    def __init__(self) -> None:
        self.started_at: datetime = datetime.now(timezone.utc)
        self.mail_loop_enabled: bool = False
        self.last_pass_at: datetime | None = None
        self.last_error: str | None = None
        self.passes: int = 0


# ---------------------------------------------------------------------------------------------------------------------------------
# JSON (camelCase keys are written by the services; datetimes are ISO-8601 UTC with a Z, decimals are numbers)
# ---------------------------------------------------------------------------------------------------------------------------------
def iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _default(o: Any) -> Any:
    if isinstance(o, datetime):
        return iso(o)
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() and abs(o) < 10**15 else float(o)
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return dataclasses.asdict(o)
    raise TypeError(f"not JSON serialisable: {type(o).__name__}")


def json_response(data: Any, status: int = 200) -> Response:
    return Response(json.dumps(data, default=_default, separators=(",", ":")), status_code=status, media_type="application/json")


def _bad_request() -> Response:
    return Response(status_code=400)


def _unauthorized() -> Response:
    return json_response({"error": "Please sign in."}, 401)


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    first = fwd.split(",")[0].strip() if fwd else ""
    if first:
        return first
    return request.client.host if request.client else "?"


def _from_portal(request: Request) -> bool:
    """A request that changes anything must come from our own page (a form on another site cannot add this header)."""
    return request.headers.get("x-requested-with") == PORTAL_HEADER


async def _login_body(request: Request) -> tuple[str | None, str | None, str | None] | None:
    """LoginBody(Role, Id, Code): property names are case-insensitive; None for a body that cannot be bound (400)."""
    try:
        d = json.loads(await request.body())
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    low = {str(k).lower(): v for k, v in d.items()}
    out = []
    for k in ("role", "id", "code"):
        v = low.get(k)
        if v is not None and not isinstance(v, str):
            return None
        out.append(v)
    return out[0], out[1], out[2]


def _database(sql: Any) -> tuple[bool, str]:
    try:
        conn = sql.open()
        try:
            cur = conn.cursor()
            cur.execute("SELECT DB_NAME()")
            row = cur.fetchone()
            return True, f"connected to {row[0] if row else None}"
        finally:
            conn.close()
    except Exception as ex:
        return False, type(ex).__name__


def create_app(configuration: Any, sql: Any, health: LoopHealth, dashboard: Any, auth: AuthService, portal: Any,
               requests_limiter: RateLimiter | None = None, verifies_limiter: RateLimiter | None = None) -> FastAPI:
    """The FastAPI application with the C# routes. `configuration` only needs .get(key, default)."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    requests_rl = requests_limiter or RateLimiter(8, timedelta(minutes=10))
    verifies_rl = verifies_limiter or RateLimiter(20, timedelta(minutes=10))

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def health_check() -> Response:
        ok, detail = _database(sql)
        env = configuration.get("ASPNETCORE_ENVIRONMENT") or configuration.get("DOTNET_ENVIRONMENT") or "Production"
        now = datetime.now(timezone.utc)
        return json_response({
            "application": "BUCreditTransfer",
            "status": "healthy" if ok else "degraded",
            "version": VERSION,
            "environment": env,
            "startedUtc": health.started_at,
            "uptimeMinutes": int((now - health.started_at).total_seconds() // 60),
            "database": {"ok": ok, "detail": detail},
            "mailLoop": {"enabled": health.mail_loop_enabled, "passes": health.passes, "lastPassUtc": health.last_pass_at, "lastError": health.last_error},
        }, 200 if ok else 503)

    app.add_api_route("/health", health_check, methods=["GET"])
    app.add_api_route(BASE + "/health", health_check, methods=["GET"])

    def page() -> Response:
        return Response(PORTAL_HTML, media_type="text/html; charset=utf-8")

    app.add_api_route("/", page, methods=["GET"])
    app.add_api_route(BASE, page, methods=["GET"])

    def who(request: Request):
        return auth.read_token(request.cookies.get(COOKIE))

    def guard(run: Callable[[], Response]) -> Response:
        """A failure shows a plain message, and the cause stays in the log."""
        try:
            return run()
        except Exception:
            log.exception("Web request failed.")
            return json_response({"error": "The service could not read the database right now."}, 503)

    # ---- sign in and out
    @app.post(BASE + "/auth/request")
    async def auth_request(request: Request) -> Response:
        body = await _login_body(request)
        if body is None or not _from_portal(request):
            return _bad_request()
        if not requests_rl.allow(_ip(request)):
            return json_response({"error": "Too many requests. Please wait a few minutes and try again."}, 429)
        auth.request_code(body[0] or "", body[1] or "")
        return json_response({"ok": True})   # the same answer whether or not the address is registered

    @app.post(BASE + "/auth/verify")
    async def auth_verify(request: Request) -> Response:
        body = await _login_body(request)
        if body is None or not _from_portal(request):
            return _bad_request()
        if not verifies_rl.allow(_ip(request)):
            return json_response({"error": "Too many attempts. Please wait a few minutes and try again."}, 429)
        session = auth.verify(body[0] or "", body[1] or "", body[2] or "")
        if session is None:
            return json_response({"error": "That code is not right, or it has expired. Please request a new one."}, 401)
        local = (request.url.hostname or "") in ("localhost", "127.0.0.1")
        response = json_response({"ok": True, "role": session.role, "name": session.name})
        response.set_cookie(COOKIE, auth.create_token(session), expires=session.expires, httponly=True, secure=not local, samesite="lax", path=BASE)
        return response

    @app.post(BASE + "/auth/logout")
    def auth_logout(request: Request) -> Response:
        if not _from_portal(request):
            return _bad_request()
        response = json_response({"ok": True})
        response.delete_cookie(COOKIE, path=BASE)
        return response

    @app.get(BASE + "/auth/me")
    def auth_me(request: Request) -> Response:
        s = who(request)
        return json_response({"role": s.role, "name": s.name} if s is not None else {"role": None, "name": ""})

    # ---- staff only: the dashboard and the AI metrics
    def not_staff(request: Request) -> Response | None:
        s = who(request)
        return None if s is not None and s.role == ADMIN else _unauthorized()

    @app.get(BASE + "/dashboard/data")
    def dashboard_data(request: Request) -> Response:
        return not_staff(request) or guard(lambda: json_response(dashboard.data()))

    @app.get(BASE + "/dashboard/metrics")
    def dashboard_metrics(request: Request) -> Response:
        return not_staff(request) or guard(lambda: json_response(dashboard.metrics()))

    @app.get(BASE + "/dashboard/list")
    def dashboard_list(request: Request, kind: str | None = None, bucket: str | None = None) -> Response:
        def run() -> Response:
            lst = dashboard.list(kind or "", bucket or "")
            return json_response(lst) if lst is not None else Response(status_code=404)
        return not_staff(request) or guard(run)

    # ---- a student: only their own courses (the student is taken from the signed cookie, never from the request)
    @app.get(BASE + "/student/data")
    def student_data(request: Request) -> Response:
        s = who(request)
        if s is None or s.role != STUDENT:
            return _unauthorized()

        def run() -> Response:
            data = portal.data(s.subject)
            return json_response(data) if data is not None else _unauthorized()
        return guard(run)

    return app


def parse_listen_url(url: str) -> tuple[str, int]:
    """First URL of an ASPNETCORE_URLS style value ('http://+:80;https://...'): host and port ('+' and '*' mean all interfaces)."""
    first = url.split(";")[0].strip()
    first = first.replace("://+", "://0.0.0.0").replace("://*", "://0.0.0.0")
    p = urlparse(first)
    return p.hostname or "0.0.0.0", p.port or (443 if p.scheme == "https" else 80)


class StatusWebHost:
    """Runs the FastAPI app with uvicorn in a background thread: start() / stop()."""

    def __init__(self, configuration: Any, sql: Any, health: LoopHealth, dashboard: Any, auth: AuthService, portal: Any) -> None:
        self._configuration = configuration
        self._sql, self._health, self._dashboard, self._auth, self._portal = sql, health, dashboard, auth, portal
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self.url = self._url()

    def _url(self) -> str:
        c = self._configuration
        port = c.get("PORT")
        return c.get("ASPNETCORE_URLS") or (f"http://0.0.0.0:{port}" if port not in (None, "") else None) or c.get("Web:Url") or DEFAULT_URL

    def create_app(self) -> FastAPI:
        return create_app(self._configuration, self._sql, self._health, self._dashboard, self._auth, self._portal)

    def start(self, wait_seconds: float = 10.0) -> None:
        import uvicorn

        if self._thread is not None:
            return
        host, port = parse_listen_url(self.url)
        self._server = uvicorn.Server(uvicorn.Config(self.create_app(), host=host, port=port, log_level="warning", access_log=False))
        self._thread = threading.Thread(target=self._server.run, name="status-web", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + wait_seconds
        while not self._server.started and self._thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        log.info("Web portal listening on %s (/BUCreditTransfer, /health).", self.url)

    def stop(self, timeout: float = 10.0) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout)
        self._server, self._thread = None, None

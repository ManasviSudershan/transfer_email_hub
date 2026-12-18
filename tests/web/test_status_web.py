import json
import socket
import urllib.request
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from transfer_agent.bootstrap.config import Config
from transfer_agent.web.auth_service import ADMIN, STUDENT, AuthService, Session
from transfer_agent.web.portal_page import HTML
from transfer_agent.web.status_web import LoopHealth, StatusWebHost, create_app, parse_listen_url
from .fakes import (NOW, FakeDashboard, FakeIdentities, FakeLogins, FakeOptions, FakePortal, FakeRules, FakeSender, FakeSql,
                    FakeTemplates, MutableClock)

H = {"X-Requested-With": "bu-portal"}


def build(sql=None, dashboard=None, config=None):
    clock = MutableClock()
    sender = FakeSender()
    auth = AuthService(FakeLogins(), FakeIdentities(), FakeRules(), FakeTemplates(), sender, FakeOptions(), clock)
    portal = FakePortal()
    health = LoopHealth()
    app = create_app(config or Config({}), sql or FakeSql(), health, dashboard or FakeDashboard(), auth, portal)
    return TestClient(app, base_url="http://localhost"), auth, sender, portal, health, clock


def sign_in(client, sender, role, ident):
    assert client.post("/BUCreditTransfer/auth/request", json={"role": role, "id": ident}, headers=H).json() == {"ok": True}
    return client.post("/BUCreditTransfer/auth/verify", json={"role": role, "id": ident, "code": sender.last_code()}, headers=H)


def test_page_served_on_both_paths_with_security_headers():
    c, *_ = build()
    for path in ("/", "/BUCreditTransfer"):
        r = c.get(path)
        assert r.status_code == 200 and r.headers["content-type"] == "text/html; charset=utf-8"
        assert r.text == HTML and "Boston University Credit Transfer" in r.text
        assert r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"


def test_health_healthy_shape():
    c, _, _, _, health, _ = build(config=Config({"ASPNETCORE_ENVIRONMENT": "Staging"}))
    health.mail_loop_enabled, health.passes = True, 3
    for path in ("/health", "/BUCreditTransfer/health"):
        r = c.get(path)
        j = r.json()
        assert r.status_code == 200 and j["status"] == "healthy" and j["application"] == "BUCreditTransfer"
        assert j["database"] == {"ok": True, "detail": "connected to credittransfer"}
        assert j["mailLoop"] == {"enabled": True, "passes": 3, "lastPassUtc": None, "lastError": None}
        assert j["environment"] == "Staging" and j["version"] and j["startedUtc"].endswith("Z") and j["uptimeMinutes"] == 0


def test_health_degraded_when_database_is_down():
    c, *_ = build(sql=FakeSql(fail=True))
    r = c.get("/health")
    assert r.status_code == 503
    assert r.json()["status"] == "degraded" and r.json()["database"] == {"ok": False, "detail": "ConnectionError"}
    assert r.json()["environment"] == "Production"


def test_state_changing_posts_need_the_portal_header():
    c, *_ = build()
    for path in ("request", "verify", "logout"):
        r = c.post(f"/BUCreditTransfer/auth/{path}", json={"role": "admin", "id": "x", "code": "1"})
        assert r.status_code == 400


def test_bad_body_is_400():
    c, *_ = build()
    assert c.post("/BUCreditTransfer/auth/request", content=b"nope", headers=H).status_code == 400
    assert c.post("/BUCreditTransfer/auth/request", json={"role": 5}, headers=H).status_code == 400


def test_request_always_ok_even_for_unknown_address():
    c, _, sender, *_ = build()
    r = c.post("/BUCreditTransfer/auth/request", json={"role": "admin", "id": "nobody@x.org"}, headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True} and sender.sent == []
    assert c.post("/BUCreditTransfer/auth/request", json={}, headers=H).json() == {"ok": True}


def test_verify_wrong_code_401():
    c, _, sender, *_ = build()
    c.post("/BUCreditTransfer/auth/request", json={"role": "admin", "id": "staff@bu.example"}, headers=H)
    r = c.post("/BUCreditTransfer/auth/verify", json={"role": "admin", "id": "staff@bu.example", "code": "abcdef"}, headers=H)
    assert r.status_code == 401 and "not right" in r.json()["error"]
    assert "set-cookie" not in r.headers


def test_admin_sign_in_cookie_attributes_and_routes():
    c, _, sender, *_ = build()
    r = sign_in(c, sender, "admin", "staff@bu.example")
    assert r.status_code == 200 and r.json() == {"ok": True, "role": "admin", "name": "staff@bu.example"}
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("bu_session=") and "HttpOnly" in cookie and "Path=/BUCreditTransfer" in cookie
    assert "SameSite=lax" in cookie and "Secure" not in cookie and "expires=" in cookie.lower()
    assert c.get("/BUCreditTransfer/auth/me").json() == {"role": "admin", "name": "staff@bu.example"}
    assert c.get("/BUCreditTransfer/dashboard/data").json()["cases"] == {"total": 1}
    assert c.get("/BUCreditTransfer/dashboard/metrics").json() == {"totals": {"costUsd": 0.0123}}
    ok = c.get("/BUCreditTransfer/dashboard/list", params={"kind": "cases", "bucket": "all"})
    assert ok.json() == {"title": "All cases", "columns": ["Case"], "rows": [["TC-1"]]}
    assert c.get("/BUCreditTransfer/dashboard/list", params={"kind": "x", "bucket": "y"}).status_code == 404
    assert c.get("/BUCreditTransfer/dashboard/list").status_code == 404
    # an admin has no student data
    assert c.get("/BUCreditTransfer/student/data").status_code == 401


def test_cookie_is_secure_off_localhost():
    c, _, sender, *_ = build()
    c = TestClient(c.app, base_url="https://portal.example.org")
    r = sign_in(c, sender, "admin", "staff@bu.example")
    assert "Secure" in r.headers["set-cookie"]


def test_logout_clears_cookie_and_session():
    c, _, sender, *_ = build()
    sign_in(c, sender, "admin", "staff@bu.example")
    r = c.post("/BUCreditTransfer/auth/logout", headers=H)
    assert r.json() == {"ok": True} and "bu_session=" in r.headers["set-cookie"] and "Max-Age=0" in r.headers["set-cookie"]
    assert c.get("/BUCreditTransfer/auth/me").json() == {"role": None, "name": ""}
    assert c.get("/BUCreditTransfer/dashboard/data").status_code == 401


def test_signed_out_endpoints():
    c, *_ = build()
    for p in ("dashboard/data", "dashboard/metrics", "dashboard/list?kind=cases&bucket=all", "student/data"):
        r = c.get("/BUCreditTransfer/" + p)
        assert r.status_code == 401 and r.json() == {"error": "Please sign in."}
    assert c.get("/BUCreditTransfer/auth/me").json() == {"role": None, "name": ""}


def test_forged_cookie_rejected():
    c, auth, *_ = build()
    token = auth.create_token(Session(ADMIN, "a", "a", NOW + timedelta(hours=1)))
    c.cookies.set("bu_session", token[:-3] + "AAA", path="/BUCreditTransfer")
    assert c.get("/BUCreditTransfer/dashboard/data").status_code == 401


def test_student_data_uses_subject_from_cookie_only():
    c, _, sender, portal, *_ = build()
    sign_in(c, sender, "student", "U1234")
    r = c.get("/BUCreditTransfer/student/data", params={"buId": "OTHER"})
    assert r.json()["student"]["firstName"] == "Jordan" and portal.asked == ["U1234"]
    assert c.get("/BUCreditTransfer/dashboard/data").status_code == 401   # not staff


def test_failure_is_plain_503():
    c, _, sender, *_ = build(dashboard=FakeDashboard(fail=True))
    sign_in(c, sender, "admin", "staff@bu.example")
    r = c.get("/BUCreditTransfer/dashboard/data")
    assert r.status_code == 503 and r.json() == {"error": "The service could not read the database right now."}


def test_rate_limits():
    c, *_ = build()
    codes = [c.post("/BUCreditTransfer/auth/request", json={"role": "admin", "id": "x"}, headers=H).status_code for _ in range(9)]
    assert codes == [200] * 8 + [429]
    codes = [c.post("/BUCreditTransfer/auth/verify", json={"role": "admin", "id": "x", "code": "1"}, headers={**H, "X-Forwarded-For": "9.9.9.9, 1.1.1.1"}).status_code
             for _ in range(21)]
    assert codes[:20] == [401] * 20 and codes[20] == 429
    # a different client address has its own budget
    assert c.post("/BUCreditTransfer/auth/verify", json={"role": "admin", "id": "x", "code": "1"}, headers={**H, "X-Forwarded-For": "8.8.8.8"}).status_code == 401


def test_parse_listen_url():
    assert parse_listen_url("http://0.0.0.0:8080") == ("0.0.0.0", 8080)
    assert parse_listen_url("http://+:5000;https://+:5001") == ("0.0.0.0", 5000)
    assert parse_listen_url("http://localhost") == ("localhost", 80)


def test_host_url_precedence():
    mk = lambda d: StatusWebHost(Config(d), FakeSql(), LoopHealth(), None, None, None).url
    assert mk({}) == "http://0.0.0.0:8080"
    assert mk({"Web": {"Url": "http://0.0.0.0:9000"}}) == "http://0.0.0.0:9000"
    assert mk({"PORT": "8123", "Web": {"Url": "http://0.0.0.0:9000"}}) == "http://0.0.0.0:8123"
    assert mk({"PORT": "8123", "ASPNETCORE_URLS": "http://+:7000"}) == "http://+:7000"


def test_host_starts_and_stops_a_real_server():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    auth = AuthService(FakeLogins(), FakeIdentities(), FakeRules(), FakeTemplates(), FakeSender(), FakeOptions(), MutableClock())
    host = StatusWebHost(Config({"Web": {"Url": f"http://127.0.0.1:{port}"}}), FakeSql(), LoopHealth(), FakeDashboard(), auth, FakePortal())
    host.start()
    try:
        body = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5).read())
        assert body["status"] == "healthy"
    finally:
        host.stop()
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2)

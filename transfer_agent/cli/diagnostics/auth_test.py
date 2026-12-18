"""Port of AuthTest.cs. End-to-end test of the web sign-in against the database: the real web host runs inside the test (on a local port) with a recording
stand-in for the mailbox, so no email is sent and the sign-in codes are read from the recorded messages. Temporary students, cases and courses (.invalid
addresses) are removed at the end; admin.emails is put back. Run with: --auth-test"""
from __future__ import annotations

import base64
import http.cookiejar
import json
import random
import re
import time
import urllib.error
import urllib.request
from typing import Any

from transfer_agent.domain.clock import Clock
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.dashboard_repository import DashboardRepository
from transfer_agent.data.repositories.decision_repository import DecisionRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.format_repository import FormatRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository
from transfer_agent.data.repositories.login_repository import LoginRepository
from transfer_agent.data.repositories.match_repository import MatchRepository
from transfer_agent.data.repositories.metrics_repository import MetricsRepository
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.data.repositories.packet_repository import PacketRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.cli.diagnostics._common import Checker, attr, decision_options, exit_code, load, short_tag
from transfer_agent.cli.diagnostics.intake_test import RecordingGateway

OWN = "bu.transfer.intake@gmail.com"
BASE = "/BUCreditTransfer"


class _Http:
    """A tiny HTTP client that returns (status, body) for every answer, errors included. With a cookie jar it keeps the session; without one it is bare."""

    def __init__(self, base: str, jar: http.cookiejar.CookieJar | None) -> None:
        self.base = base
        handlers: list[Any] = [urllib.request.HTTPCookieProcessor(jar)] if jar is not None else []
        self.opener = urllib.request.build_opener(*handlers)

    def send(self, method: str, path: str, body: Any = None, portal_header: bool = True, headers: dict[str, str] | None = None) -> tuple[int, str]:
        data = None
        hdrs: dict[str, str] = dict(headers or {})
        if portal_header:
            hdrs["X-Requested-With"] = "bu-portal"
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        elif method == "POST":
            data = b""
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=hdrs)
        try:
            with self.opener.open(req, timeout=30) as res:
                return res.status, res.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")


def run_checks(factory: Any, schema: Any) -> bool:
    t = Checker()
    check = t.check

    schema.apply()
    tag = short_tag()
    ada = {"id": "UTESTAU1", "email": f"{tag}-ada@test.invalid", "case": f"BU-TC-9999-A{tag}"}
    bob = {"id": "UTESTAU2", "email": f"{tag}-bob@test.invalid", "case": f"BU-TC-9999-B{tag}"}
    admin = f"{tag}-admin@test.invalid"
    admin_before = factory.scalar("SELECT value FROM rule_settings WHERE setting_key = 'admin.emails'") or ""
    port = 8131 + random.randint(0, 49)
    base_uri = f"http://127.0.0.1:{port}"

    gateway = RecordingGateway()
    options = MailOptions(user=OWN)
    guarded = load("GuardedMailSender", "transfer_agent.infrastructure.guarded_mail_sender")(gateway, OutboundLogRepository(factory), options)
    rules = RulesConfigRepository(factory)
    identities = IdentityRepository(factory)
    cases = CaseRepository(factory)
    course_repo = CourseRepository(factory)
    packet_repo = PacketRepository(factory)
    equivalencies = EquivalencyRepository(factory, FormatRepository(factory))
    logins = LoginRepository(factory)
    clock = Clock()
    from transfer_agent.web.auth_service import AuthService
    from transfer_agent.web.dashboard import DashboardService
    from transfer_agent.web.status_web import LoopHealth, StatusWebHost
    from transfer_agent.web.student_portal import StudentPortalService
    from transfer_agent.application.case_snapshot import CaseSnapshotLoader
    from transfer_agent.application.metrics_report import MetricsReport

    auth = AuthService(logins, identities, rules, EmailTemplateRepository(factory), guarded, decision_options("auth-test-key-0123456789abcdefghij"), clock)
    snapshots = CaseSnapshotLoader(cases, identities, course_repo, DecisionRepository(factory), SyllabusRequestRepository(factory), packet_repo, MatchRepository(factory), equivalencies)
    portal = StudentPortalService(logins, snapshots, CatalogRepository(factory), identities, options, clock)
    dashboard = DashboardService(DashboardRepository(factory), rules, MetricsReport(MetricsRepository(factory), rules), MetricsRepository(factory), clock)
    host = StatusWebHost({"ASPNETCORE_URLS": base_uri}, factory, LoopHealth(), dashboard, auth, portal)

    jar = http.cookiejar.CookieJar()
    web = _Http(base_uri, jar)
    bare = _Http(base_uri, None)

    def last_code() -> str | None:
        if not gateway.sent:
            return None
        m = re.search(r"code is (\d{6})", gateway.sent[-1].text_body)
        return m.group(1) if m else ""

    def request(role: str, id_: str) -> int:
        return web.send("POST", BASE + "/auth/request", {"role": role, "id": id_})[0]

    def verify(c: _Http, role: str, id_: str, code: str) -> int:
        return c.send("POST", BASE + "/auth/verify", {"role": role, "id": id_, "code": code})[0]

    def cookie_named(name: str) -> http.cookiejar.Cookie | None:
        return next((c for c in jar if c.name == name), None)

    started = False
    try:
        factory.execute("UPDATE rule_settings SET value = @admin WHERE setting_key = 'admin.emails'", {"admin": admin})
        factory.execute("INSERT INTO students (bu_id, name, email, program, start_term) VALUES (@aid, 'Ada Tester', @aemail, 'Computer Science', 'Fall 2026'), "
                        "(@bid, 'Bob Other', @bemail, 'Biology', 'Fall 2026')", {"aid": ada["id"], "aemail": ada["email"], "bid": bob["id"], "bemail": bob["email"]})
        factory.execute("INSERT INTO cases (case_id, bu_id, status, thread_subject) VALUES (@ac, @aid, 'WITH_EVALUATOR', 'auth test'), (@bc, @bid, 'WITH_EVALUATOR', 'auth test')",
                        {"ac": ada["case"], "aid": ada["id"], "bc": bob["case"], "bid": bob["id"]})

        def doc(case_id: str) -> int:
            return int(factory.scalar("INSERT INTO documents (case_id, message_id, file_name, size_bytes, sha256, status) "
                                      "VALUES (@caseId, @mid, 'x.pdf', 1, @sha, 'stored') RETURNING doc_id", {"caseId": case_id, "mid": f"{tag}-{case_id}@test.invalid", "sha": "a" * 64}))

        ada_doc, bob_doc = doc(ada["case"]), doc(bob["case"])

        def course(case_id: str, doc_id: int, row: int, code: str, title: str, status: str, bu_credits: Any = None, bu_course: str | None = None) -> None:
            factory.execute("""INSERT INTO courses (case_id, doc_id, row_no, code, title, status, term, grade, credits_raw, credits_bu, bu_course, rule_outcome)
                  VALUES (@caseId, @doc, @row, @code, @title, @status, 'Fall 2025', 'B', 4, @buCredits, @buCourse, 'eligible')""",
                            {"caseId": case_id, "doc": doc_id, "row": row, "code": code, "title": title, "status": status, "buCredits": bu_credits, "buCourse": bu_course})

        course(ada["case"], ada_doc, 1, "CIS 210", "Data Structures", "MATCHED", 4, "CAS CS 112")
        course(ada["case"], ada_doc, 2, "BIOL 220", "Cell Biology", "WITH_EVALUATOR")
        course(ada["case"], ada_doc, 3, "ENGL 101", "Composition", "AWAITING_SYLLABUS")
        course(ada["case"], ada_doc, 4, "ART 100", "Drawing", "DENIED")
        course(ada["case"], ada_doc, 5, "MATH 150", "Calculus", "ELECTIVE", 3)
        course(bob["case"], bob_doc, 1, "SECRET 999", "Bob's private course", "WITH_EVALUATOR")

        host.start()
        started = True
        for _ in range(40):
            try:
                if bare.send("GET", "/health", portal_header=False)[0] < 300:
                    break
            except OSError:
                pass
            time.sleep(0.25)

        # ---- the page and what is public
        status, body = bare.send("GET", BASE)
        check(status == 200 and "Boston University" in body and "Synthetic data only" not in body and "SECRET 999" not in body,
              "W1. the page is served, carries the Boston University header, has no 'synthetic data' banner and holds no data")
        for path in (BASE + "/dashboard/data", BASE + "/dashboard/metrics", BASE + "/dashboard/list?kind=cases&bucket=all", BASE + "/student/data"):
            check(bare.send("GET", path)[0] == 401, f"W2. {path} needs a sign-in")
        check(web.send("POST", BASE + "/auth/request", {"role": "student", "id": ada["id"]}, portal_header=False)[0] == 400,
              "W3. a sign-in request that does not come from our own page is refused")

        # ---- unknown people get the same answer and no email
        before = len(gateway.sent)
        unknown = request("student", f"{tag}-nobody@test.invalid")
        check(unknown == 200 and len(gateway.sent) == before, "W4. an unknown student gets the same answer as a known one, and no email is sent")
        check(request("admin", ada["email"]) == 200 and len(gateway.sent) == before, "W5. a student's address is not a staff address: no staff code is sent")

        # ---- a student: wrong codes lock a code, a new code works
        check(request("student", ada["id"]) == 200 and len(gateway.sent) == before + 1 and gateway.sent[-1].to == ada["email"] and len(last_code() or "") == 6,
              "W6. a student signing in by BU id gets a six-digit code at the address on record", gateway.sent[-1].to if gateway.sent else None)
        good1 = last_code()
        wrong = "111111" if good1 == "000000" else "000000"
        for _ in range(5):
            verify(web, "student", ada["id"], wrong)
        check(verify(web, "student", ada["id"], good1) == 401, "W7. after five wrong tries the code is locked, even the right one no longer works")
        check(request("student", ada["email"]) == 200 and gateway.sent[-1].to == ada["email"], "W8. signing in by email address works too, and asks for a fresh code")
        good2 = last_code()
        check(verify(web, "student", ada["id"], good2) == 200, "W9. the right code signs the student in")
        check(verify(bare, "student", ada["id"], good2) == 401, "W10. a code works only once")

        me = json.loads(web.send("GET", BASE + "/auth/me")[1])
        check(me.get("role") == "student" and me.get("name") == "Ada Tester", "W11. the session says who is signed in")

        # ---- the student's own courses, and nothing else
        status, data = web.send("GET", BASE + "/student/data")
        doc_json = json.loads(data)
        ada_case = next((c for c in doc_json["cases"] if c["caseId"] == ada["case"]), None)
        courses = {} if ada_case is None else {c["code"]: c for c in ada_case["courses"]}
        check(status == 200 and doc_json["student"]["firstName"] == "Ada" and len(courses) == 5, "W12. the student sees their own case with all five courses", data[:300])
        check(courses.get("CIS 210", {}).get("label") == "Credit approved" and "CAS CS 112" in courses["CIS 210"]["detail"]
              and courses["MATH 150"]["label"] == "Accepted as elective credit" and courses["ART 100"]["tone"] == "no"
              and courses["BIOL 220"]["tone"] == "wait" and courses["ENGL 101"]["tone"] == "act",
              "W13. every course shows its own state: approved with the BU course, elective, not accepted, with faculty, and a syllabus still needed")
        check(ada_case is not None and ada_case["securedCredits"] == "7", "W14. the secured credits add up (4 + 3)")
        check("SECRET 999" not in data and "Bob" not in data and bob["case"] not in data and bob["email"] not in data, "W15. nothing of another student appears")
        check(web.send("GET", BASE + "/dashboard/data")[0] == 401 and web.send("GET", BASE + "/dashboard/metrics")[0] == 401,
              "W16. a student cannot open the staff dashboard or the AI metrics")

        # ---- the cookie cannot be forged, and signing out works
        session = cookie_named("bu_session")
        cookie = session.value if session is not None else ""
        check(len(cookie) > 40 and session is not None and session.has_nonstandard_attr("HttpOnly"), "W16b. the session is a signed cookie the page's scripts cannot read (HttpOnly)")
        forged = cookie[:-3] + ("BBB" if cookie.endswith("AAA") else "AAA")
        check(bare.send("GET", BASE + "/student/data", headers={"Cookie": "bu_session=" + forged})[0] == 401, "W17. an altered cookie is rejected")

        # a cookie for Ada cannot be turned into one for Bob by editing the payload: the signature no longer matches
        parts = cookie.split(".")
        payload = base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4)).decode("utf-8")
        edited = base64.urlsafe_b64encode(payload.replace(ada["id"], bob["id"]).encode("utf-8")).decode("ascii").rstrip("=")
        check(bare.send("GET", BASE + "/student/data", headers={"Cookie": f"bu_session={edited}.{parts[1]}"})[0] == 401, "W18. a cookie edited to name another student is rejected")
        check(web.send("POST", BASE + "/auth/logout")[0] == 200 and web.send("GET", BASE + "/student/data")[0] == 401, "W19. signing out ends the session")

        # ---- an expired code
        request("student", bob["id"])
        factory.execute("UPDATE login_codes SET expires_at = now() - interval '1 minute' WHERE role = 'student' AND subject = @id", {"id": bob["id"]})
        check(verify(web, "student", bob["id"], last_code() or "") == 401, "W20. an expired code is refused")

        # ---- staff
        sent = len(gateway.sent)
        check(request("admin", admin) == 200 and len(gateway.sent) == sent + 1 and gateway.sent[-1].to == admin, "W21. a staff address on the list gets a code")
        check(verify(web, "admin", admin, last_code() or "") == 200, "W22. the right code signs the staff member in")
        status, dash = web.send("GET", BASE + "/dashboard/data")
        check(status == 200 and '"cases"' in dash and web.send("GET", BASE + "/dashboard/metrics")[0] == 200
              and web.send("GET", BASE + "/dashboard/list?kind=cases&bucket=all")[0] == 200, "W23. staff can open the dashboard, the metrics and the lists")
        check(web.send("GET", BASE + "/student/data")[0] == 401, "W24. a staff sign-in is not a student sign-in")
    finally:
        if started:
            try:
                host.stop()
            except Exception:
                pass
        factory.execute("UPDATE rule_settings SET value = @adminBefore WHERE setting_key = 'admin.emails'", {"adminBefore": admin_before})
        factory.execute("""DELETE FROM login_codes WHERE subject IN (@a, @b, @admin);
            DELETE FROM courses WHERE case_id IN (@ac, @bc);
            DELETE FROM documents WHERE case_id IN (@ac, @bc);
            DELETE FROM cases WHERE case_id IN (@ac, @bc);
            DELETE FROM outbound_log WHERE to_address LIKE @like;
            DELETE FROM students WHERE bu_id IN (@a, @b)""", {"a": ada["id"], "b": bob["id"], "admin": admin, "ac": ada["case"], "bc": bob["case"], "like": f"%{tag}%"})

    print("ALL PASSED" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    return exit_code(run_checks(attr(container, "sql_connection_factory"), attr(container, "schema_migrator")))

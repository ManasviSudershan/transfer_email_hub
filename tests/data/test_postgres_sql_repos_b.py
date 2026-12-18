"""Every statement the (group B) repositories issue must parse as PostgreSQL and contain no T-SQL leftovers. No database needed."""
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

pglast = pytest.importorskip("pglast")

from transfer_agent.data.connection import convert_named_params
from transfer_agent.data.repositories.info_answer_repository import InfoAnswerRepository
from transfer_agent.data.repositories.llm_usage_repository import LlmUsageRepository, LlmUsageRow
from transfer_agent.data.repositories.login_repository import LoginRepository
from transfer_agent.data.repositories.match_repository import CourseMatchRecord, MatchRepository
from transfer_agent.data.repositories.metrics_repository import MetricsRepository
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.data.repositories.packet_repository import PacketRepository
from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.data.repositories.status_repository import StatusRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.data.loaders.workbook_loader import WorkbookLoader

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


class _Rec:
    """Recording stand-in for SqlConnectionFactory / SqlSession / transaction."""

    def __init__(self):
        self.statements: list[tuple[str, list]] = []

    def _run(self, sql, params):
        text, args = convert_named_params(sql, params)
        self.statements.append((text, args))

    def query(self, sql, params=None):
        self._run(sql, params)
        return []

    def query_one(self, sql, params=None):
        self._run(sql, params)
        return None

    def query_rows(self, sql, params=None):
        self._run(sql, params)
        return []

    def scalar(self, sql, params=None):
        self._run(sql, params)
        return 0

    def execute(self, sql, params=None):
        self._run(sql, params)
        return 1

    def execute_many(self, sql, rows):
        for r in rows:
            self._run(sql, r)

    @contextmanager
    def session(self):
        yield self

    @contextmanager
    def transaction(self):
        yield self


class _Schema:
    def apply(self):
        pass


def _workbook(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Programs"
    ws.append(["area"] + ["h"] * 17)
    ws.append(["CS", "BS CS", "CAS", "BS", "rules", "url"] + ["x"] * 12)
    for sheet in ("BU Courses", "Northeastern Courses", "NYU Courses"):
        w = wb.create_sheet(sheet)
        w.append(["code", "title", "prog", "req", "cr", "ver", "n", "u"])
        w.append(["CS 101", "Intro", "CS", "core", 4, "Yes", "n", "u"])
    cm = wb.create_sheet("Course Match")
    cm.append(["h"] * 13)
    cm.append(["CS 101", "Intro", "", "", "CS 1000", "", "", "Full", "CS-UY 1", "", "", "Partial", "note"])
    p = tmp_path / "wb.xlsx"
    wb.save(p)
    return str(p)


def _capture(tmp_path) -> list[tuple[str, list]]:
    f = _Rec()
    InfoAnswerRepository(f).add("C1", 1, "m", "t")
    InfoAnswerRepository(f).get_by_case("C1")
    LlmUsageRepository(f).record(LlmUsageRow("C1", "a", "m", 1, 2, 3, 4, None))
    lr = LoginRepository(f)
    lr.create("student", "a@b.c", "h", NOW)
    lr.count_since("student", "a@b.c", NOW)
    lr.get_latest("student", "a@b.c")
    lr.add_attempt(1)
    lr.mark_used(1)
    lr.get_student_case_ids("U1")
    mr = MatchRepository(f)
    mr.save(CourseMatchRecord("C1", 1, "Equivalent", "CS 1", None, None, "High", None, "{}", None, "llm", None, None, "m", 1, 2, 3))
    mr.get_by_case("C1")
    mr.get_cached("k")
    mr.save_cache("k", "{}", "m")
    me = MetricsRepository(f)
    for ids in (None, ["C1", "C2"]):
        me.get_case_counts(ids)
        me.get_usage_by_case(ids)
        me.get_reuse_steps(ids)
        me.get_match_sources(ids)
        me.count_courses(ids)
        me.get_timelines(ids)
        me.get_receipt_latencies(ids)
    ol = OutboundLogRepository(f)
    ol.count_sent_last_hour("A@b.c")
    ol.record("a@b.c", "s", "m", "receipt", False, None, "C1")
    pr = PacketRepository(f)
    pr.get_active_evaluators("CS")
    pr.create("C1", "CS", "e@x.y", "E", [(1, 10), (2, 11)])
    pr.set_message_id(1, "m")
    pr.delete_unsent(1)
    pr.get(1)
    pr.get_by_case("C1")
    pr.get_items(1)
    pr.get_cases_ready_for_packet()
    pm = ProcessedMessageRepository(f)
    pm.is_known("<x@y>")
    assert pm.try_claim("<x@y>", "s", "subj") is True
    pm.complete("<x@y>", "r", "o", "C1")
    pm.get_case_ids(["a", "b"])
    pm.get_stuck(timedelta(hours=1))
    RulesConfigRepository(f).get_all()
    StatusFolderRepository(f).get_all()
    st = StatusRepository(f)
    st.last_signature("C1")
    st.record_notification("C1", "sig", "r")
    st.get_cases_ready_to_post()
    st.last_batch_at()
    st.add_batch("r", "m", [("C1", 1), ("C1", 2)])
    st.get_posted_course_ids("C1")
    sr = SyllabusRequestRepository(f)
    sr.add("C1", 1)
    sr.get_by_case("C1")
    sr.get_open("C1")
    sr.mark_received(1, None, "u")
    sr.get_all_open()
    sr.mark_reminded("C1", 1, NOW)
    sr.get_received("C1")
    sr.get_cases_with_unmatched()
    WorkbookLoader(f, _Schema()).load(_workbook(tmp_path))
    return f.statements


def _to_dollar(sql: str) -> str:
    n = 0

    def repl(_m):
        nonlocal n
        n += 1
        return f"${n}"

    return re.sub(r"%s|\?", repl, sql)


LEFTOVERS = ["TOP ", "ISNULL(", "GETUTCDATE", "SYSUTCDATETIME", "dbo.", "OUTPUT ", "SCOPE_IDENTITY", "MERGE", "[", "DATEDIFF", "DATEADD", "NOLOCK"]


def test_all_statements_parse_and_have_no_tsql(tmp_path):
    stmts = _capture(tmp_path)
    assert len(stmts) > 60
    for sql, _args in stmts:
        pglast.parse_sql(_to_dollar(sql))
        upper = sql.upper()
        for bad in LEFTOVERS:
            assert bad.upper() not in upper, f"{bad!r} in: {sql}"


def test_one_statement_per_execute(tmp_path):
    for sql, _ in _capture(tmp_path):
        assert len(pglast.parse_sql(_to_dollar(sql))) == 1, sql


def test_try_claim_uses_on_conflict_and_inserts_returning():
    f = _Rec()
    ProcessedMessageRepository(f).try_claim("<a>", None, None)
    assert "ON CONFLICT (message_id) DO NOTHING" in f.statements[0][0]
    f = _Rec()
    PacketRepository(f).create("C1", "CS", "e@x.y", None, [])
    assert any("RETURNING packet_id" in s for s, _ in f.statements)

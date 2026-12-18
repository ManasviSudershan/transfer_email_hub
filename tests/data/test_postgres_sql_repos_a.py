"""Every SQL statement issued by the repositories (group A) must parse as PostgreSQL and contain no T-SQL leftovers.
A recording fake factory captures the final text; no database is involved."""
import re
from dataclasses import dataclass
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

import pytest

pglast = pytest.importorskip("pglast")

from transfer_agent.data.repositories.alert_repositories import PacketReminderRepository, StaffAlertRepository
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusRepository, BuSyllabusRow
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.connection import convert_named_params
from transfer_agent.data.repositories.course_repository import CourseRepository, CourseRow
from transfer_agent.data.repositories.dashboard_repository import DashboardRepository
from transfer_agent.data.repositories.decision_repository import DecisionRepository, ProposedDecision
from transfer_agent.data.repositories.document_repository import DocumentRecord, DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.format_repository import FormatRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository

LEFTOVERS = [r"\bTOP\s*[\d(]", r"ISNULL\(", r"GETUTCDATE", r"SYSUTCDATETIME", r"\bdbo\.", r"\bOUTPUT\b", r"SCOPE_IDENTITY", r"\bMERGE\b", r"\[", r"\bHASHBYTES\b",
             r"\bNOLOCK\b", r"\bN'"]


class FakeSession:
    def __init__(self, log, rows):
        self.log, self.rows = log, rows

    def _rec(self, sql, params):
        text, args = convert_named_params(sql, params)
        self.log.append(text)

    def query(self, sql, params=None):
        self._rec(sql, params)
        q = self.rows.get("query", [])
        if isinstance(q, dict):  # substring of the SQL -> rows
            return next((list(v) for k, v in q.items() if k in sql), [])
        return list(q)

    def query_one(self, sql, params=None):
        self._rec(sql, params)
        return self.rows.get("query_one")

    def query_rows(self, sql, params=None):
        self._rec(sql, params)
        return list(self.rows.get("query_rows", []))

    def scalar(self, sql, params=None):
        self._rec(sql, params)
        return self.rows.get("scalar", 1)

    def execute(self, sql, params=None):
        self._rec(sql, params)
        return 1

    def execute_many(self, sql, rows):
        for r in rows:
            self._rec(sql, r)


class FakeFactory(FakeSession):
    def __init__(self, **rows):
        super().__init__([], rows)

    @contextmanager
    def session(self):
        yield self

    transaction = session


def _numbered(sql):
    sql = sql.replace("%%", "\0")
    n = 0

    def repl(_):
        nonlocal n
        n += 1
        return f"${n}"

    sql = re.sub(r"%s|\?", repl, sql)
    return sql.replace("\0", "%")


def _check(f):
    assert f.log, "no SQL captured"
    for text in f.log:
        for pat in LEFTOVERS:
            assert not re.search(pat, text, re.I if pat in (r"\bTOP\s*[\d(]",) else 0), (pat, text)
        pglast.parse_sql(_numbered(text))


D = Decimal
NOW = datetime(2026, 1, 1)


def _syllabus(sha="a"):
    return BuSyllabusRow("BU", "CS 101", "Fall", "1", "T", D(4), "f.pdf", 3, sha, 1, "text", b"%PDF")


def _course_row():
    return CourseRow("c", 1, 1, "I", 1, "M", "T", D(4), D(4), "semester", "A", "P", "F", "{}", "[]", "ok", D(4), "[]", "[]", False)


@dataclass
class _Sig:
    column_headers = ["a"]
    credit_label = "Credits"
    term_style = None
    grade_style = None
    page_columns = 1
    multi_page = False
    notes = None


def _calls():
    """(label, factory kwargs, callable(factory))"""
    def alerts(f):
        r = StaffAlertRepository(f)
        assert r.try_record("k", "c", "r" * 2000) is True
        r.mark_emailed("k")
        r.get_new_human_review(); r.get_new_rows_in_review(); r.get_new_quarantined()

    def reminders(f):
        r = PacketReminderRepository(f)
        r.get_unanswered(); r.get_waiting_items(1); r.record(1, 2)

    def syllabus(f):
        r = BuSyllabusRepository(f)
        r.upsert(_syllabus())
        r.get_coverage("BU"); r.get_current_text("BU", "X")
        r.get_current_pdf("BU", "X"); r.get_corpus("bu only"); r.get_catalog_version()
        r.get_current_files(["A", "B"]); r.get_all_current_text()
        r.update_header("X", None, None, None, None); r.update_header("X", "t", "v", "ti", D(3))

    def case(f):
        r = CaseRepository(f)
        assert r.reserve_case_id(2026) == "BU-TC-2026-0001"
        r.insert(CaseRecord("c", "b", "INTAKE", "s", None, None, None))
        r.set_receipt_message_id("c", "m"); r.set_status("c", "X"); r.find("c"); r.get_owner_email("c")

    def catalog(f):
        r = CatalogRepository(f)
        r.get_bu_courses(True); r.get_bu_courses(False); r.get_bu_catalog(); r.get_bu_titles(); r.save_outcomes("c", "[]")

    def course(f):
        r = CourseRepository(f)
        r.replace_for_document(1, [_course_row()]); r.set_match(1, "MATCHED", None, "s", None, None, None)
        r.set_status(1, "X"); r.get_for_matching("c"); r.get_by_case("c")

    def dash(f):
        r = DashboardRepository(f)
        r.get_cases(); r.get_courses(); r.get_open_case_terms(); r.get_usage_by_model(); r.get_recent_calls(5)
        try:
            r.get_match_resolution()
        except Exception:
            pass

    def decision(f):
        r = DecisionRepository(f)
        r.save_proposed(1, [ProposedDecision(1, 1, "approve"), (2, 2, "deny", None, None, "t")], "reply", "m")
        r.get(1, "proposed"); r.confirm(1); r.mark_packet_decided(1); r.get_confirmed_by_case("c")

    def document(f):
        r = DocumentRepository(f)
        assert r.record(DocumentRecord("c", "m", "f", None, 1, "s", "stored", None, "p")) == 1
        r.set_content(1, "verified", None); r.set_kind(1, "syllabus"); r.get_info_answer_files("c"); r.get_stored("c")
        r.get_pending_review("c"); r.has_stored("c", "s")

    def template(f):
        EmailTemplateRepository(f).get("k")

    def equiv(f):
        r = EquivalencyRepository(f, FormatRepository(f))
        r.get_official("I"); r.get_suggested("I"); r.get_institutions(["a", "b"]); r.record_reuse(1, "c", 1)
        r.add_approved("I", "M1", None, None, None, "B", None, "me", None, "n")
        r.find_approval("I", "M1", None, "B"); r.find_approval("I", "M1", D(4), "B")
        r.seed_demo()

    def fmt(f):
        r = FormatRepository(f)
        r.get_all(); r.touch(1, True); r.set_status(1, "verified", "Semester", "me"); r.delete_for_institutions(["Some College"])
        r.insert("I", "fp", _Sig(), "semester", None, None)

    def identity(f):
        r = IdentityRepository(f)
        r.find_by_bu_id("U1"); r.find("A@B.com")

    row = {"id": "I-1", "name": "Some College"}
    format_row = dict(format_id=1, institution_id="I", institution_name="n", fingerprint="f", status="unverified", calendar=None,
                      signature_json='{"column_headers":[]}', times_seen=1, times_flagged=0)
    return [
        ("alerts", {}, alerts), ("reminders", {}, reminders),
        ("syllabus_empty", {"scalar": b"x", "query": [], "query_rows": [("A", "t")]}, syllabus),
        ("syllabus_same", {"scalar": b"x", "query": {"AS cur": [{"sha": "a", "cur": True}]}, "query_rows": [("A", "t")]}, syllabus),
        ("syllabus_other", {"scalar": b"x", "query": {"AS cur": [{"sha": "b", "cur": True}]}}, syllabus),
        ("syllabus_back", {"scalar": b"x", "query": {"AS cur": [{"sha": "a", "cur": False}]}}, syllabus),
        ("case", {"scalar": 1}, case), ("catalog", {}, catalog), ("course", {}, course),
        ("dashboard", {}, dash), ("decision", {}, decision), ("document", {"scalar": 1}, document), ("template", {"query_one": {"key": "k", "subject_template": "s", "text_template": "t", "html_template": None}}, template),
        ("equiv", {"scalar": 1, "query": {"AS id": [{"id": "I-1", "name": "Some College", "status": "verified"}]}}, equiv),
        ("format", {"query": {"AS id": [row], "transcript_formats f": [format_row]}, "scalar": 7, "query_one": dict(format_row)}, fmt),
        ("format_conflict", {"query": [], "scalar": None, "query_one": dict(format_row)}, fmt),
        ("identity", {"query_one": {"bu_id": "U", "name": "n", "start_term": None, "email": "e", "program": None}}, identity),
    ]


@pytest.mark.parametrize("label,rows,fn", _calls(), ids=[c[0] for c in _calls()])
def test_statements_parse_and_are_postgres(label, rows, fn):
    f = FakeFactory(**rows)
    fn(f)
    _check(f)


def test_case_number_is_a_single_atomic_statement():
    f = FakeFactory(scalar=42)
    assert CaseRepository(f).reserve_case_id(2026) == "BU-TC-2026-0042"
    assert len(f.log) == 1 and "ON CONFLICT (year) DO UPDATE" in f.log[0] and "RETURNING last_number" in f.log[0]


def test_staff_alert_duplicate_returns_false():
    class Dup(FakeFactory):
        def execute(self, sql, params=None):
            super().execute(sql, params)
            return 0

    assert StaffAlertRepository(Dup()).try_record("k", None, "r") is False

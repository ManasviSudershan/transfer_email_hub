"""schema.sql is PostgreSQL 15 for Supabase. No server is needed: pglast (the real PostgreSQL parser) checks every statement."""
import re
from pathlib import Path

import pglast
import pytest
from pglast import ast, enums

from transfer_agent.data.schema.schema_migrator import SCHEMA_PATH, read_schema_script

ROOT = Path(__file__).resolve().parents[2]
SUPABASE_COPY = ROOT / "supabase" / "schema.sql"


@pytest.fixture(scope="module")
def script() -> str:
    return read_schema_script()


@pytest.fixture(scope="module")
def statements(script):
    return [s.stmt for s in pglast.parse_sql(script)]


def _tables(statements):
    return [s.relation.relname for s in statements if isinstance(s, ast.CreateStmt)]


def test_whole_script_parses_and_has_many_statements(statements):
    assert len(statements) > 90
    assert isinstance(statements[0], ast.CreateExtensionStmt) and statements[0].extname == "citext"


def test_every_statement_is_idempotent(statements):
    for s in statements:
        if isinstance(s, ast.CreateStmt):
            assert s.if_not_exists, s.relation.relname
        elif isinstance(s, ast.IndexStmt):
            assert s.if_not_exists, s.idxname
        elif isinstance(s, ast.CreateExtensionStmt):
            assert s.if_not_exists
        elif isinstance(s, ast.InsertStmt):
            assert s.onConflictClause is not None, s.relation.relname
            assert s.onConflictClause.action == enums.OnConflictAction.ONCONFLICT_NOTHING
        else:
            assert isinstance(s, (ast.DoStmt, ast.AlterTableStmt)), type(s).__name__


def test_every_table_has_row_level_security_and_no_policies(script, statements):
    tables = _tables(statements)
    # staff_alerts is created inside a DO block (so that its "already known" rows are seeded once)
    tables.append("staff_alerts")
    assert len(tables) == len(set(tables)) == 33
    enabled = []
    for s in statements:
        if isinstance(s, ast.AlterTableStmt):
            cmds = [c.subtype for c in s.cmds]
            assert cmds == [enums.AlterTableType.AT_EnableRowSecurity]
            enabled.append(s.relation.relname)
    assert sorted(enabled) == sorted(tables)
    assert not re.search(r"(?i)\bCREATE\s+POLICY\b", script)


def test_no_t_sql_leftovers(script):
    body = "\n".join(l for l in script.splitlines() if not l.lstrip().startswith("--"))  # the header comment names the old types on purpose
    for token in ("dbo.", "NVARCHAR", "GETUTCDATE", "SYSUTCDATETIME", "IDENTITY(", "ISNULL(", "DATETIME2", "VARBINARY", "UNIQUEIDENTIFIER", "MERGE ",
                  "sys.indexes", "OBJECT_ID", "COL_LENGTH", "HASHBYTES"):
        assert token not in body, token
    assert not re.search(r"^\s*GO\s*$", script, re.M | re.I)
    assert not re.search(r"\bBIT\b", body)


def test_seed_inserts_present(script, statements):
    seeded = {}
    for s in statements:
        if isinstance(s, ast.InsertStmt):
            seeded[s.relation.relname] = seeded.get(s.relation.relname, 0) + len(s.selectStmt.valuesLists)
    assert seeded["status_folders"] == 14
    assert seeded["rule_settings"] == 12 + 7 + 2 + 4 + 2 + 3 + 3 + 3
    assert seeded["email_templates"] == 19
    for key in ("receipt", "needs_info", "unknown_sender", "unsafe_file", "document_issues", "syllabus_request", "syllabus_received",
                "syllabus_reminder", "evaluator_packet", "decision_confirm", "student_question", "decision_notice", "info_received",
                "status_update", "posting_list", "case_closed", "staff_alert", "evaluator_reminder", "login_code"):
        assert f"'{key}'," in script, key
    assert "ON CONFLICT (template_key) DO NOTHING" in script and "ON CONFLICT (setting_key) DO NOTHING" in script


def test_email_templates_keep_their_text(script):
    # %, quotes and {{ }} sit inside plain string literals; nothing in them may be altered by the translation
    assert "{{- for f in files }}" in script
    assert "width=\"{{ c.coverage_pct }}%\"" in script
    assert "school''s catalogue" in script


def test_case_insensitive_columns_use_citext(script):
    body = script
    for table, column in (("students", "email"), ("students", "bu_id"), ("evaluators", "email"), ("cases", "case_id"),
                          ("institutions", "institution_id"), ("catalog_courses", "code"), ("email_templates", "template_key"),
                          ("rule_settings", "setting_key"), ("status_folders", "status_key")):
        m = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", body, re.S)
        assert m and re.search(rf"^\s+{column}\s+citext\b", m.group(1), re.M), (table, column)


def test_typed_columns(script):
    assert re.search(r"low_confidence\s+boolean GENERATED ALWAYS AS \(.*\) STORED", script)
    assert re.search(r"pdf\s+bytea NOT NULL", script)
    assert re.search(r"CREATE UNIQUE INDEX IF NOT EXISTS UX_bu_syllabi_current ON bu_syllabi \(institution_id, course_code\) WHERE is_current;", script)
    assert "GENERATED ALWAYS AS IDENTITY PRIMARY KEY" in script


def test_supabase_copy_is_identical():
    assert SUPABASE_COPY.read_bytes() == Path(SCHEMA_PATH).read_bytes()

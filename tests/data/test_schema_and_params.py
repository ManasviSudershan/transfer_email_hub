"""Pieces of the data layer that need no database: @name -> %s conversion, error detection, row mapping."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from transfer_agent.data.connection import (InvalidOperationError, SqlConnectionFactory, SqlOptions, convert_named_params, is_duplicate_key, map_row,
                                            rows_as_dicts)
from transfer_agent.data.schema.schema_migrator import read_schema_script


# --- schema (details in test_postgres_schema.py) ---------------------------------------------------------------------------
def test_schema_has_every_table_the_repositories_use():
    import re

    script = read_schema_script()
    for table in ("cases", "case_counters", "courses", "documents", "email_templates", "evaluator_packets", "packet_items", "evaluator_decisions",
                  "processed_messages", "outbound_log", "llm_usage", "staff_alerts", "login_codes", "syllabus_requests", "bu_syllabi",
                  "equivalency_official", "equivalency_suggested", "transcript_formats", "institutions", "students", "evaluators", "status_folders",
                  "rule_settings", "posting_batches", "posting_items", "status_notifications", "match_cache", "course_matches", "info_answers",
                  "reuse_log", "packet_reminders", "catalog_courses", "programs"):
        assert re.search(rf"CREATE TABLE (IF NOT EXISTS )?{table}\b", script), table


# --- parameter conversion --------------------------------------------------------------------------------------------------
def test_named_to_positional():
    sql, args = convert_named_params("UPDATE t SET a = @a, b = @b WHERE id = @id", {"a": 1, "b": "x", "id": 7})
    assert sql == "UPDATE t SET a = %s, b = %s WHERE id = %s"
    assert args == [1, "x", 7]


def test_repeated_parameter_is_repeated():
    sql, args = convert_named_params("SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM t WHERE k = @k) AND @k <> ''", {"k": "z"})
    assert sql.count("%s") == 2 and args == ["z", "z"]


def test_in_list_expands_and_empty_list_is_false():
    sql, args = convert_named_params("WHERE c IN @codes AND x = @x", {"codes": ["a", "b", "c"], "x": 1})
    assert sql == "WHERE c IN (%s, %s, %s) AND x = %s" and args == ["a", "b", "c", 1]
    sql, args = convert_named_params("WHERE c IN @codes", {"codes": []})
    assert sql == "WHERE c IN (NULL)" and args == []


def test_metrics_style_scope():
    sql, args = convert_named_params("WHERE (@all = 1 OR case_id IN @ids)", {"all": 0, "ids": ["-"]})
    assert sql == "WHERE (%s = 1 OR case_id IN (%s))" and args == [0, "-"]


def test_literals_quoted_identifiers_comments_and_dollar_quotes_are_untouched():
    sql, args = convert_named_params(
        "SELECT '@no', 'it''s @no', \"@col\", E'a\\'@no', $$ @no $$, $tag$ @no $tag$, @x -- @c\n/* @d */ , @y", {"x": 1, "y": 2})
    assert sql == "SELECT '@no', 'it''s @no', \"@col\", E'a\\'@no', $$ @no $$, $tag$ @no $tag$, %s -- @c\n/* @d */ , %s"
    assert args == [1, 2]


def test_percent_signs_are_escaped_everywhere():
    sql, args = convert_named_params("SELECT x FROM t WHERE a LIKE 'ab%' AND b LIKE @p || '%' -- 100%\nAND c % 2 = 0", {"p": "q"})
    assert sql == "SELECT x FROM t WHERE a LIKE 'ab%%' AND b LIKE %s || '%%' -- 100%%\nAND c %% 2 = 0" and args == ["q"]


def test_operators_and_casts_are_untouched():
    sql, args = convert_named_params("SELECT a @> b, a @@ b, @n::int, x::text FROM t", {"n": "5"})
    assert sql == "SELECT a @> b, a @@ b, %s::int, x::text FROM t" and args == ["5"]


def test_parameter_names_match_ignoring_case_and_underscores():
    @dataclass
    class P:
        case_id: str
        bu_id: str

    sql, args = convert_named_params("@CaseId @buId @CASEID", P("C", "B"))
    assert args == ["C", "B", "C"]


def test_missing_parameter_raises():
    with pytest.raises(KeyError):
        convert_named_params("SELECT @nope", {})


def test_naive_datetimes_are_bound_as_utc_and_aware_ones_untouched():
    tz = timezone(timedelta(hours=2))
    aware = datetime(2026, 1, 1, 12, 0, tzinfo=tz)
    _, args = convert_named_params("@t @u", {"t": aware, "u": datetime(2026, 1, 1, 12, 0)})
    assert args == [aware, datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)]
    assert args[0].utcoffset() == timedelta(hours=2)


def test_null_parameters_stay_parameters():
    sql, args = convert_named_params("WHERE a IS NOT DISTINCT FROM @a", {"a": None})
    assert sql == "WHERE a IS NOT DISTINCT FROM %s" and args == [None]


def test_converted_text_is_what_psycopg_sends():
    from psycopg import adapt
    from psycopg._queries import PostgresQuery

    sql, args = convert_named_params("SELECT 'a%' AS p, @x AS x", {"x": 3})
    q = PostgresQuery(adapt.Transformer())
    q.convert(sql, args)
    assert q.query == b"SELECT 'a%' AS p, $1 AS x"
    sql, args = convert_named_params("SELECT 'a%'", None)
    q = PostgresQuery(adapt.Transformer())
    q.convert(sql, args)
    assert q.query == b"SELECT 'a%'"


# --- errors / connection ---------------------------------------------------------------------------------------------------
def test_duplicate_key_detection():
    import psycopg.errors

    class E(Exception):
        sqlstate = "23505"

    class Other(Exception):
        sqlstate = "23503"

    assert is_duplicate_key(E("duplicate key value violates unique constraint"))
    assert is_duplicate_key(psycopg.errors.UniqueViolation("x"))
    assert not is_duplicate_key(Other("fk")) and not is_duplicate_key(ValueError("23505"))


def test_empty_connection_string_is_a_clear_error():
    assert SqlOptions().connection_string == ""
    for cs in ("", "   "):
        with pytest.raises(InvalidOperationError, match=r"Database:ConnectionString"):
            SqlConnectionFactory(SqlOptions(cs)).open()
    with pytest.raises(InvalidOperationError, match="Session pooler"):
        SqlConnectionFactory().query("SELECT 1")


def test_describe_hides_credentials():
    f = SqlConnectionFactory("postgresql://postgres.abc:sekret@aws-0-eu.pooler.supabase.com:5432/postgres?sslmode=require")
    d = f.describe()
    assert d == "postgres @ aws-0-eu.pooler.supabase.com" and "sekret" not in d


# --- row mapping -----------------------------------------------------------------------------------------------------------
class FakeCursor:
    description = [("CaseId",), ("Credits",), ("At",)]

    def fetchall(self):
        return [("C1", Decimal("4.00"), datetime(2026, 1, 2, 3, 4, 5))]


def test_rows_become_dicts_with_aware_utc_datetimes():
    (row,) = rows_as_dicts(FakeCursor())
    assert row["CaseId"] == "C1" and row["Credits"] == Decimal("4.00")
    assert row["At"] == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_map_row_to_dataclass_ignores_case_and_underscores():
    from transfer_agent.data.repositories.case_repository import CaseRecord

    rec = map_row(CaseRecord, {"CaseId": "C", "BuId": "B", "Status": "S", "ThreadSubject": "T", "StudentMessageId": None,
                               "StudentReferences": None, "ReceiptMessageId": None, "CreatedAt": None})
    assert rec == CaseRecord("C", "B", "S", "T", None, None, None)


def test_case_id_format_and_message_key():
    from transfer_agent.data.repositories.case_repository import CaseRepository
    from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository

    assert CaseRepository.format(2026, 42) == "BU-TC-2026-0042"
    assert ProcessedMessageRepository.key(" <abc@x> ") == "abc@x"
    long_key = ProcessedMessageRepository.key("<" + "a" * 500 + ">")
    assert long_key.startswith("sha256:") and long_key == "sha256:" + long_key[7:].upper() and len(long_key) == 7 + 64


def test_workbook_cell_helpers():
    from transfer_agent.data.loaders.workbook_loader import _number, _text

    assert _text("  x ") == "x" and _text("-") is None and _text("—") is None and _text(None) is None and _text(4.0) == "4"
    assert _number(3) == Decimal(3) and _number(3.5) == Decimal("3.5") and _number("4") == Decimal(4) and _number("n/a") is None


def test_aware_datetimes_from_the_server_are_converted_to_utc():
    class Cur:
        description = [("At",)]

        def fetchall(self):
            return [(datetime(2026, 1, 2, 5, 0, tzinfo=timezone(timedelta(hours=2))),)]

    assert rows_as_dicts(Cur())[0]["At"] == datetime(2026, 1, 2, 3, 0, tzinfo=timezone.utc)
    assert rows_as_dicts(Cur())[0]["At"].utcoffset() == timedelta(0)

"""PostgreSQL (Supabase) access, replacing the SQL Server / pyodbc layer (port of SqlConnectionFactory.cs / SqlOptions.cs).

Repositories keep ``@name`` parameters in their SQL text. :func:`convert_named_params` turns that text into psycopg ``%s`` markers
(repeated parameters are repeated, list values expand to ``IN (%s, %s, ...)`` like Dapper's ``IN @ids``; literal ``%`` is escaped as ``%%``).
List values deliberately expand to separate untyped parameters instead of ``= ANY(%s)``: an untyped literal takes the type of the other
side, so a comparison with a ``citext`` column stays case-insensitive (``citext = text[]`` would silently become case-sensitive).

Connection model: ``SqlConnectionFactory.open()`` returns a raw psycopg connection (autocommit off, session time zone UTC). The convenience
helpers on the factory (``query``, ``execute`` ...) open a short-lived connection per call, like Dapper did, and commit after each statement.
``factory.transaction()`` gives one connection for several statements that commit together.

Connection string: a libpq URI or key/value string, configured as ``Database:ConnectionString`` (Supabase: Project Settings > Database >
Connection string > Session pooler, port 5432, with ``sslmode=require``).
"""
from __future__ import annotations

import dataclasses
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterator, Mapping, Protocol, Sequence, TypeVar

# SQLSTATE for a unique / primary key violation (SqlException.Number 2627 in the C# code).
DUPLICATE_KEY = "23505"

NO_CONNECTION_STRING_MESSAGE = (
    "No database connection string is configured. Set Database:ConnectionString in config.local.json (or the environment variable "
    "Database__ConnectionString). For Supabase use Project Settings > Database > Connection string > Session pooler (port 5432), "
    "for example postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require"
)

T = TypeVar("T")


class InvalidOperationError(RuntimeError):
    """Counterpart of .NET InvalidOperationException."""


@dataclass
class SqlOptions:
    connection_string: str = ""


class ISqlConnectionFactory(Protocol):
    def open(self) -> Any: ...


# --------------------------------------------------------------------------------------------------------------------------------
# errors
# --------------------------------------------------------------------------------------------------------------------------------
def is_duplicate_key(exc: BaseException) -> bool:
    """True for SQLSTATE 23505 (unique_violation: PRIMARY KEY / UNIQUE constraint or unique index)."""
    return getattr(exc, "sqlstate", None) == DUPLICATE_KEY


# --------------------------------------------------------------------------------------------------------------------------------
# @name -> %s conversion
# --------------------------------------------------------------------------------------------------------------------------------
def _norm_key(name: str) -> str:
    return name.replace("_", "").lower()


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_" or ch == "$"


def _params_to_map(params: Any) -> dict[str, Any]:
    """Accepts a dict, a dataclass instance or any object with attributes. Keys are matched ignoring case and underscores."""
    if params is None:
        return {}
    if isinstance(params, Mapping):
        items = params.items()
    elif dataclasses.is_dataclass(params) and not isinstance(params, type):
        items = ((f.name, getattr(params, f.name)) for f in dataclasses.fields(params))
    else:
        items = ((k, v) for k, v in vars(params).items())
    return {_norm_key(str(k)): v for k, v in items}


def _normalise_value(value: Any) -> Any:
    """Naive datetimes are UTC by contract (timestamptz columns would otherwise read them in the session zone)."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


_DOLLAR_TAG = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$")


def convert_named_params(sql: str, params: Any = None) -> tuple[str, list[Any]]:
    """Replaces ``@name`` markers with ``%s`` and returns the positional values.

    * markers inside string literals (``'..'``, ``E'..'``), quoted identifiers, ``$$ dollar quotes $$`` and comments are left alone, but
      every literal ``%`` anywhere is doubled (``%%``) because the text is handed to psycopg together with parameters;
    * ``@@`` and a bare ``@`` (the ``@>`` operator, ...) are left alone;
    * a marker used twice yields two ``%s`` and the value twice;
    * a list / tuple / set value expands to ``(%s, %s, ...)`` like Dapper's ``IN @ids`` (an empty list becomes ``(NULL)``, which
      matches nothing, whatever the column type).
    """
    values = _params_to_map(params)
    out: list[str] = []
    args: list[Any] = []
    i, n = 0, len(sql)

    def skip_quoted(start: int, quote: str, backslash: bool) -> int:
        j = start + 1
        while j < n:
            c = sql[j]
            if backslash and c == "\\":
                j += 2
                continue
            if c == quote:
                if j + 1 < n and sql[j + 1] == quote:
                    j += 2
                    continue
                return j + 1
            j += 1
        return n

    while i < n:
        ch = sql[i]
        prev = sql[i - 1] if i else " "
        if ch == "'":
            escaped = prev in "eE" and not (i >= 2 and _is_ident_char(sql[i - 2]))
            j = skip_quoted(i, "'", escaped)
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif ch == '"':
            j = skip_quoted(i, '"', False)
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif ch == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif ch == "/" and sql.startswith("/*", i):
            j = sql.find("*/", i + 2)  # PostgreSQL block comments nest; none of ours do
            j = n if j < 0 else j + 2
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif ch == "$" and not _is_ident_char(prev) and (m := _DOLLAR_TAG.match(sql, i)):
            tag = m.group(0)
            j = sql.find(tag, m.end())
            j = n if j < 0 else j + len(tag)
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif ch == "%":
            out.append("%%")
            i += 1
        elif ch == "@":
            if i + 1 < n and sql[i + 1] == "@":  # @@ (text search operator)
                out.append("@@")
                i += 2
                continue
            j = i + 1
            while j < n and _is_ident_char(sql[j]):
                j += 1
            name = sql[i + 1 : j]
            if not name or _is_ident_char(prev):
                out.append("@")
                i += 1
                continue
            key = _norm_key(name)
            if key not in values:
                raise KeyError(f"SQL parameter @{name} has no value")
            value = values[key]
            if isinstance(value, (list, tuple, set, frozenset)):
                seq = list(value)
                if not seq:
                    out.append("(NULL)")
                else:
                    out.append("(" + ", ".join("%s" for _ in seq) + ")")
                    args.extend(_normalise_value(v) for v in seq)
            else:
                out.append("%s")
                args.append(_normalise_value(value))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out), args


# --------------------------------------------------------------------------------------------------------------------------------
# rows
# --------------------------------------------------------------------------------------------------------------------------------
def _convert_value(value: Any) -> Any:
    """Datetimes are handed out as aware UTC (a naive one is taken to be UTC already)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return value


class Row(dict):
    """A result row keyed by column name. Postgres folds unquoted aliases to lower case (``AS Code`` -> ``code``),
    so lookups ignore case and underscores: ``row["Code"]``, ``row["code"]`` and ``row["requirement_type"]`` all work."""

    def _resolve(self, key):
        if isinstance(key, str):
            want = key.replace("_", "").lower()
            for k in dict.keys(self):
                if isinstance(k, str) and k.replace("_", "").lower() == want:
                    return k
        return key

    def __missing__(self, key):
        real = self._resolve(key)
        if real is key or real == key:
            raise KeyError(key)
        return dict.__getitem__(self, real)

    def get(self, key, default=None):
        return dict.get(self, self._resolve(key), default)

    def __contains__(self, key):
        return dict.__contains__(self, self._resolve(key))


def rows_as_dicts(cursor: Any) -> list[dict[str, Any]]:
    """All remaining rows of the cursor as dicts keyed by column name (datetimes become aware UTC)."""
    if cursor.description is None:
        return []
    names = [d[0] for d in cursor.description]
    return [Row({n: _convert_value(v) for n, v in zip(names, row)}) for row in cursor.fetchall()]


def rows_as_tuples(cursor: Any) -> list[tuple[Any, ...]]:
    if cursor.description is None:
        return []
    return [tuple(_convert_value(v) for v in row) for row in cursor.fetchall()]


_FIELD_CACHE: dict[type, dict[str, str]] = {}
_FIELD_LOCK = threading.Lock()


def _field_map(cls: type) -> dict[str, str]:
    cached = _FIELD_CACHE.get(cls)
    if cached is None:
        with _FIELD_LOCK:
            cached = {_norm_key(f.name): f.name for f in dataclasses.fields(cls)}
            _FIELD_CACHE[cls] = cached
    return cached


def map_row(cls: type[T], row: Mapping[str, Any]) -> T:
    """Builds a dataclass from a row; column names match field names ignoring case and underscores (``CaseId`` == ``case_id``)."""
    fields = _field_map(cls)
    kwargs = {fields[_norm_key(k)]: v for k, v in row.items() if _norm_key(k) in fields}
    return cls(**kwargs)  # type: ignore[call-arg]


def map_rows(cls: type[T], rows: Sequence[Mapping[str, Any]]) -> list[T]:
    return [map_row(cls, r) for r in rows]


def to_date(value: Any) -> date | None:
    """Timestamp column -> DateOnly."""
    if value is None:
        return None
    return value.date() if isinstance(value, datetime) else value


# --------------------------------------------------------------------------------------------------------------------------------
# session / factory
# --------------------------------------------------------------------------------------------------------------------------------
class SqlSession:
    """Statements on one connection. With ``autocommit`` every statement commits (or rolls back on error) on its own."""

    def __init__(self, conn: Any, autocommit: bool) -> None:
        self.conn = conn
        self._autocommit = autocommit

    def _run(self, sql: str, params: Any, fetch: str) -> Any:
        text, args = convert_named_params(sql, params)
        cur = self.conn.cursor()
        try:
            cur.execute(text, args)  # always with a (possibly empty) list, so that %% is unescaped
            if fetch == "dicts":
                result: Any = rows_as_dicts(cur)
            elif fetch == "tuples":
                result = rows_as_tuples(cur)
            elif fetch == "count":
                result = cur.rowcount
            else:
                result = None
            if self._autocommit:
                self.conn.commit()
            return result
        except BaseException:
            if self._autocommit:
                try:
                    self.conn.rollback()
                except Exception:  # pragma: no cover
                    pass
            raise
        finally:
            cur.close()

    def query(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        return self._run(sql, params, "dicts")

    def query_rows(self, sql: str, params: Any = None) -> list[tuple[Any, ...]]:
        return self._run(sql, params, "tuples")

    def query_one(self, sql: str, params: Any = None) -> dict[str, Any] | None:
        rows = self._run(sql, params, "dicts")
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Any = None) -> Any:
        rows = self._run(sql, params, "tuples")
        return rows[0][0] if rows else None

    def execute(self, sql: str, params: Any = None) -> int:
        """Runs the statement; returns the number of rows affected."""
        return self._run(sql, params, "count")

    def execute_many(self, sql: str, rows: Sequence[Any]) -> None:
        for row in rows:
            self._run(sql, row, "none")


class SqlConnectionFactory:
    """Opens psycopg connections to the configured PostgreSQL (Supabase) database."""

    def __init__(self, options: SqlOptions | str | None = None) -> None:
        if options is None:
            options = SqlOptions()
        self.options = SqlOptions(options) if isinstance(options, str) else options

    @property
    def connection_string(self) -> str:
        return self.options.connection_string

    def describe(self) -> str:
        """``database @ host`` of the configured connection string (no credentials), for log lines."""
        try:
            from psycopg.conninfo import conninfo_to_dict

            d = conninfo_to_dict(self.options.connection_string)
            return f"{d.get('dbname') or 'postgres'} @ {d.get('host') or 'localhost'}"
        except Exception:
            return "database"

    def open(self) -> Any:
        conninfo = (self.options.connection_string or "").strip()
        if not conninfo:
            raise InvalidOperationError(NO_CONNECTION_STRING_MESSAGE)
        import psycopg

        conn = psycopg.connect(conninfo, autocommit=True)
        try:
            conn.execute("SET TIME ZONE 'UTC'")  # session scoped, so dates and ::date casts do not depend on the server default
            conn.autocommit = False
        except BaseException:
            conn.close()
            raise
        return conn

    @contextmanager
    def session(self) -> Iterator[SqlSession]:
        """One connection, every statement commits on its own (what a Dapper method with one connection did)."""
        conn = self.open()
        try:
            yield SqlSession(conn, autocommit=True)
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[SqlSession]:
        """One connection and one transaction: commit when the block ends normally, roll back on an exception."""
        conn = self.open()
        try:
            yield SqlSession(conn, autocommit=False)
            conn.commit()
        except BaseException:
            try:
                conn.rollback()
            except Exception:  # pragma: no cover
                pass
            raise
        finally:
            conn.close()

    # single-statement shortcuts (one short-lived connection each)
    def query(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        with self.session() as s:
            return s.query(sql, params)

    def query_rows(self, sql: str, params: Any = None) -> list[tuple[Any, ...]]:
        with self.session() as s:
            return s.query_rows(sql, params)

    def query_one(self, sql: str, params: Any = None) -> dict[str, Any] | None:
        with self.session() as s:
            return s.query_one(sql, params)

    def scalar(self, sql: str, params: Any = None) -> Any:
        with self.session() as s:
            return s.scalar(sql, params)

    def execute(self, sql: str, params: Any = None) -> int:
        with self.session() as s:
            return s.execute(sql, params)


@contextmanager
def transaction(factory: SqlConnectionFactory) -> Iterator[SqlSession]:
    """Context-managed transaction helper (same as ``factory.transaction()``)."""
    with factory.transaction() as tx:
        yield tx


class DbPing:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._factory = factory

    def ping(self) -> str:
        """Round-trips ``SELECT 1`` and returns ``database @ host`` for the log."""
        self._factory.scalar("SELECT 1")
        return self._factory.describe()

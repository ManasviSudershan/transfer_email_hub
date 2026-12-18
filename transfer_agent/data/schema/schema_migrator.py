"""Port of SchemaMigrator.cs: applies schema.sql (PostgreSQL) to the Supabase database. Every statement is idempotent.

The whole script is sent in one ``execute`` without parameters (psycopg then uses the simple query protocol, which accepts many
statements, ``$$`` bodies and ``%`` characters in the e-mail templates untouched). It runs in one transaction: all or nothing.
There is no create-database step: Supabase always has the ``postgres`` database.
"""
from __future__ import annotations

import logging
from pathlib import Path

from transfer_agent.data.connection import SqlConnectionFactory

log = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def read_schema_script() -> str:
    # newline="" keeps the file's line endings untouched, like StreamReader does
    with open(SCHEMA_PATH, "r", encoding="utf-8-sig", newline="") as f:
        return f.read()


class SchemaMigrator:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._factory = factory

    def apply(self) -> None:
        script = read_schema_script()
        conn = self._factory.open()  # raises InvalidOperationError when no connection string is configured
        try:
            try:
                with conn.cursor() as cur:
                    cur.execute(script)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        finally:
            conn.close()

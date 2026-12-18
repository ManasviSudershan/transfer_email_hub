"""Port of MailWorker.cs: Phase 0 startup checks (IMAP, model, SQL), then the host is asked to stop."""
from __future__ import annotations

import imaplib
import logging
from typing import Any

from transfer_agent.agents.llm.claude_options import ClaudeOptions
from transfer_agent.agents.llm.model_ping import ModelPing
from transfer_agent.data.connection import DbPing, SqlOptions
from transfer_agent.mail.imail_gateway import IMailGateway

log = logging.getLogger(__name__)


class MailWorker:
    def __init__(self, mail: IMailGateway, model: ModelPing, db: DbPing, sql: SqlOptions, ai: ClaudeOptions, lifetime: Any = None) -> None:
        """`lifetime`: a callable, or an object with stop_application(), called when the checks are done (IHostApplicationLifetime)."""
        self._mail = mail
        self._model = model
        self._db = db
        self._sql = sql
        self._ai = ai
        self._lifetime = lifetime

    def execute(self) -> None:
        try:
            self._check_imap()
            self._check_model()
            self._check_sql()
        finally:
            lt = self._lifetime
            if lt is not None:
                (lt.stop_application if hasattr(lt, "stop_application") else lt)()

    def _check_imap(self) -> None:
        try:
            self._mail.connect()
            log.info("PASS  IMAP login OK")
            folders = self._mail.list_folders()
            log.info("PASS  Listed %s folders: %s", len(folders), ", ".join(folders))
            log.info("PASS  INBOX has %s messages", self._mail.count_messages("INBOX"))
        except imaplib.IMAP4.error as ex:
            log.error("FAIL  IMAP login rejected: %s. Check 2-Step Verification, App Password (not the Gmail password), IMAP enabled.", ex)
        except Exception:
            log.error("FAIL  IMAP check", exc_info=True)

    def _check_sql(self) -> None:
        if self._sql.connection_string is None or self._sql.connection_string.strip() == "":
            log.warning("SKIP  Database: set Database:ConnectionString in config.local.json (Supabase: Project Settings > Database > Connection string > Session pooler).")
            return
        try:
            log.info("PASS  Database connected: %s", self._db.ping())
        except Exception as ex:
            log.error("FAIL  Database: %s: %s. Check the Supabase project is running (not paused), the password and the connection string.", type(ex).__name__, ex)

    def _check_model(self) -> None:
        o = self._ai
        if o.api_key is None or o.api_key.strip() == "":
            log.warning("SKIP  Claude: set Anthropic:ApiKey in config.local.json.")
            return
        try:
            r = self._model.ping()
            log.info('PASS  Claude replied "%s" (model %s, tokens in/out %s/%s)', r.reply, r.model, r.input_tokens, r.output_tokens)
            log.info("INFO  Config notes: model=%s retires=%s embeddings=none -> BM25", o.model, o.retirement_date or "(not set)")
        except Exception as ex:
            log.error("FAIL  Claude: %s: %s. Check the API key and the model name.", type(ex).__name__, ex)

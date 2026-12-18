"""Port of MailLoop.cs (+ LoopHealth): the live loop: fetch -> skip what is known -> route and act -> file -> wait for new mail.

A BackgroundService becomes a daemon thread with a stop Event.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.schema.schema_migrator import SchemaMigrator
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.mail.imail_gateway import IMailGateway

from transfer_agent.infrastructure.status_board import StatusBoard

if TYPE_CHECKING:  # owned by another port; imported lazily by name
    from transfer_agent.application.message_processor import MessageProcessor

log = logging.getLogger(__name__)


class LoopHealth:
    """What /health reports about the mail loop."""

    def __init__(self) -> None:
        self.mail_loop_enabled: bool = False
        self.last_pass_at: datetime | None = None
        self.passes: int = 0
        self.last_error: str | None = None


class MailLoop(threading.Thread):
    IDLE_TIMEOUT = timedelta(seconds=60)
    RETRY_DELAY = timedelta(seconds=15)

    def __init__(self, mail: IMailGateway, processor: "MessageProcessor", processed: ProcessedMessageRepository, folders: StatusFolderRepository,
                 board: StatusBoard, schema: SchemaMigrator, health: LoopHealth) -> None:
        super().__init__(name="mail-loop", daemon=True)
        self._mail = mail
        self._processor = processor
        self._processed = processed
        self._folders = folders
        self._board = board
        self._schema = schema
        self._health = health
        self._stop_event = threading.Event()

    @property
    def stop_event(self) -> threading.Event:
        return self._stop_event

    def stop(self, join_timeout: float | None = None) -> None:
        self._stop_event.set()
        if join_timeout is not None and self.is_alive() and threading.current_thread() is not self:
            self.join(join_timeout)

    def run(self) -> None:
        self.execute()

    def _delay(self) -> bool:
        """Waits RETRY_DELAY; True if the loop was asked to stop meanwhile."""
        return self._stop_event.wait(self.RETRY_DELAY.total_seconds())

    def execute(self) -> None:
        stop = self._stop_event
        self._health.mail_loop_enabled = True
        # A failure to start (network down, Gmail unreachable, database asleep) is retried instead of leaving a running worker that does nothing.
        while not stop.is_set():
            try:
                self._schema.apply()
                self._mail.connect()
                self._mail.ensure_folders([f.folder_path for f in self._folders.get_all()])
                log.info("Mail loop started: status folders ready, waiting for mail.")

                for s in self._processed.get_stuck(timedelta(minutes=10)):
                    log.warning('Stuck message (claimed, never completed): %s from %s "%s" since %s. '
                                "Check what happened, then delete its row from processed_messages to let the worker retry it.",
                                s.message_id, s.sender, s.subject, s.claimed_at)
                break
            except Exception:
                if stop.is_set():
                    return
                log.error("Mail loop could not start; retrying in %ss.", self.RETRY_DELAY.total_seconds(), exc_info=True)
                if self._delay():
                    return

        not_built: set[str] = set()  # messages waiting for an agent that does not exist yet: do not re-download them every pass
        while not stop.is_set():
            try:
                self._mail.connect()  # no-op while connected, reconnects after a dropped connection
                # Pass again while a pass finds work: mail that arrived during a pass would otherwise sit until the next
                # timeout, because the wait only notices messages that arrive after it starts.
                while self._pass(not_built) > 0 and not stop.is_set():
                    pass
                # cases move on without a new email: keep every case's emails in the folder of its current status
                try:
                    self._board.sweep()
                except Exception:
                    log.warning("Status board sweep failed; it will run again after the next wait.", exc_info=True)
                self._health.last_pass_at = datetime.now(timezone.utc)
                self._health.passes += 1
                self._health.last_error = None
                if stop.is_set():
                    break
                self._mail.wait_for_new_mail(self.IDLE_TIMEOUT)
            except Exception as ex:
                if stop.is_set():
                    break
                self._health.last_error = type(ex).__name__
                log.error("Mail loop pass failed; retrying in %ss.", self.RETRY_DELAY.total_seconds(), exc_info=True)
                if self._delay():
                    break
        log.info("Mail loop stopped.")

    def _pass(self, not_built: set[str]) -> int:
        """Returns how many messages this pass processed successfully. Failures are not counted, so a message that keeps
        failing cannot make the loop spin: it is retried after the next wait instead."""
        seen = 0
        for r in self._mail.list_messages("INBOX"):
            if self._stop_event.is_set():
                break
            if r.message_id in not_built or self._processed.is_known(r.message_id):
                continue
            try:
                result = self._processor.process(self._mail.get_message("INBOX", r.uid))
                status = getattr(result.status, "name", str(result.status))
                if status == "Processed":
                    seen += 1
                if status == "NotBuiltYet":
                    not_built.add(r.message_id)
                    log.info('Left in the INBOX: "%s" (%s)', r.subject, result.detail)
            except Exception:
                # The claim stays in 'processing', so the message is reported as stuck instead of being retried blindly.
                log.error('Failed while processing "%s" (%s); it is marked stuck.', r.subject, r.message_id, exc_info=True)
        return seen

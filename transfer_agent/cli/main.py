"""Port of Program.cs: configuration, the hand-wired container, the command-line flag dispatch and the live loop.

    python -m transfer_agent                      the live loop (mail loop + reminder loop, and the web portal when Web:Enabled)
    python -m transfer_agent --checks             Phase 0 connectivity checks (IMAP, model, SQL), then exit
    python -m transfer_agent --load-workbook      ... and every other flag of the C# worker (see COMMANDS and the commands module)
    python -m transfer_agent --Web:Enabled=true   configuration overrides: --Key:Sub=value

The first flag that matches (in the order of Program.cs) runs its command and the process exits with the command's exit code. An
unrecognised flag falls through to the live loop, exactly like the C# worker.
"""
from __future__ import annotations

import importlib
import logging
import signal
import sys
import threading
from typing import Any, Callable, Sequence

from transfer_agent.cli import commands
from transfer_agent.bootstrap.config import Config
from transfer_agent.bootstrap.container import Container, build_container

log = logging.getLogger("transfer_agent")

# (flags, handler) in the order of Program.cs; the first entry with a flag present in the arguments wins
Handler = Callable[[Container, Sequence[str]], int]
COMMANDS: list[tuple[tuple[str, ...], Handler | str]] = [
    (("--derive-outcomes",), commands.derive_outcomes),
    (("--load-workbook",), commands.load_workbook),
    (("--setup-folders",), commands.setup_folders),
    (("--parse-test",), "parse_eval"),
    (("--seed-equivalencies",), commands.seed_equivalencies),
    (("--case", "--review-case"), commands.case),
    (("--load-bu-syllabi", "--bu-syllabi", "--refresh-bu-syllabi"), commands.bu_syllabi),
    (("--interpret-test",), commands.interpret_test),
    (("--demo",), "demo_run"),
    (("--metrics",), commands.metrics),
    (("--status-case",), commands.status_case),
    (("--posting-run",), commands.posting_run),
    (("--packet-case",), commands.packet_case),
    (("--preview-packet", "--preview-emails"), "email_preview"),
    (("--match-test",), "match_eval"),
    (("--match-case",), commands.match_case),
    (("--retrieve",), commands.retrieve),
    (("--reminders",), commands.reminders),
    (("--pipeline-test",), "pipeline_eval"),
    (("--content-test",), "content_eval"),
    (("--rules-demo",), "rules_demo"),
    (("--format-test",), "format_eval"),
    (("--formats",), commands.formats),
    (("--format-verify", "--format-retire"), commands.format_verify_or_retire),
    (("--parse",), commands.parse),
    (("--extract",), commands.extract),
    (("--intake-test",), "intake_test"),
    (("--alerts-test",), "alerts_test"),
    (("--auth-test",), "auth_test"),
    (("--route-dry-run",), "route_dry_run"),
    (("--loop-guard-test",), "loop_guard_test"),
    (("--idempotency-test",), "idempotency_test"),
    (("--mail-selftest",), "mail_self_test"),
]


def _load_tool(module: str) -> Handler:
    mod = importlib.import_module(f"transfer_agent.cli.diagnostics.{module}")
    return mod.run


def find_command(args: Sequence[str]) -> Handler | None:
    for flags, handler in COMMANDS:
        if any(f in args for f in flags):
            return _load_tool(handler) if isinstance(handler, str) else handler
    return None


def overrides_for(args: Sequence[str]) -> dict[str, Any]:
    """The stand-ins the C# flags registered before building the host."""
    ov: dict[str, Any] = {}
    if "--demo" in args:
        # the mailbox is a recording stand-in and the people are scripted
        ov["imap_mail_gateway"] = _recording_gateway
    if "--reminders" in args:
        ov["clock"] = commands.offset_clock(args)
    if ("--preview-packet" in args or "--preview-emails" in args) and "--templates" in args:
        folder = commands.arg_at(args, "--templates")
        if folder and folder.strip():
            def folder_templates(c: Container):
                from transfer_agent.cli.diagnostics.email_preview import FolderTemplates
                return FolderTemplates(c.sql_connection_factory, folder)
            ov["email_template_repository"] = folder_templates
    return ov


def _recording_gateway(c: Container):
    from transfer_agent.cli.diagnostics.intake_test import RecordingGateway
    return RecordingGateway()


def configure_logging(config: Config) -> None:
    level_name = str(config.get("Logging:LogLevel:Default", "Information")).upper()
    level = {"TRACE": "DEBUG", "INFORMATION": "INFO", "WARNING": "WARNING", "ERROR": "ERROR", "CRITICAL": "CRITICAL", "NONE": "CRITICAL"}.get(level_name, level_name)
    logging.basicConfig(level=getattr(logging, level, logging.INFO), format="%(asctime)s %(levelname)-5s %(name)s: %(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("anthropic").setLevel(logging.WARNING)


def run_live(container: Container, stop: threading.Event | None = None) -> int:
    """The hosted services: with --checks the Phase 0 checks only; otherwise the mail loop and reminder loop (Worker:RunMailLoop, default
    true) and the web portal (Web:Enabled, default false), until Ctrl+C / SIGTERM."""
    config = container.config
    if "--checks" in container.args:
        container.mail_worker.execute()
        return 0

    stop = stop or threading.Event()
    started: list[Any] = []
    try:
        for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
            if sig is not None and threading.current_thread() is threading.main_thread():
                signal.signal(sig, lambda *_: stop.set())
    except (ValueError, OSError):
        pass

    if config.get_bool("Worker:RunMailLoop", True):
        container.mail_loop.start()
        started.append(container.mail_loop)
        container.reminder_loop.start()
        started.append(container.reminder_loop)
    if config.get_bool("Web:Enabled", False):
        container.status_web_host.start()
        started.append(container.status_web_host)
    log.info("Application started. Press Ctrl+C to shut down.")
    try:
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    finally:
        log.info("Application is shutting down...")
        stop_services(started)
    return 0


def stop_services(services: Sequence[Any]) -> None:
    """Graceful shutdown: ask every loop / host to stop, then wait for it (the loops are daemon threads, so a stuck one cannot block exit)."""
    for s in reversed(list(services)):
        try:
            s.stop()
        except Exception:
            log.exception("Stopping %s failed.", type(s).__name__)
    for s in services:
        if isinstance(s, threading.Thread) and s.is_alive() and s is not threading.current_thread():
            s.join(10)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    config = Config.load(args)
    configure_logging(config)
    container = build_container(config, args, overrides_for(args))
    handler = find_command(args)
    if handler is not None:
        return int(handler(container, args) or 0)
    return run_live(container)


if __name__ == "__main__":
    raise SystemExit(main())

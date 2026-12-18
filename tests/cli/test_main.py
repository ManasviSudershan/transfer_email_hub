import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from transfer_agent.cli import commands, main as main_mod
from transfer_agent.bootstrap.config import Config
from transfer_agent.bootstrap.container import ALIASES, Container, build_container, snake
from transfer_agent.cli.main import COMMANDS, find_command, overrides_for, run_live, stop_services

ROOT = Path(__file__).resolve().parents[2]


def test_snake():
    assert snake("CaseSnapshotLoader") == "case_snapshot_loader" and snake("IMailGateway") == "i_mail_gateway" and snake("DbPing") == "db_ping"
    assert snake("MailSelfTest") == "mail_self_test"


def test_dispatch_order_and_exactness():
    assert find_command(["--formats"]) is commands.formats
    assert find_command(["--parse"]) is commands.parse
    assert find_command(["--bu-syllabi"]) is commands.bu_syllabi and find_command(["--load-bu-syllabi", "x"]) is commands.bu_syllabi
    assert find_command(["--review-case", "TC-1"]) is commands.case
    assert find_command(["--format-retire", "3"]) is commands.format_verify_or_retire
    assert find_command(["--derive-outcomes", "--force"]) is commands.derive_outcomes
    # the first flag in COMMANDS order wins
    assert find_command(["--metrics", "--load-workbook"]) is commands.load_workbook
    # unknown flags and the Phase 0 checks fall through to the live loop
    assert find_command([]) is None and find_command(["--checks"]) is None and find_command(["--nonsense", "--Web:Enabled=true"]) is None


def test_tool_flags_map_to_tool_modules():
    tools = {p.stem for p in (ROOT / "transfer_agent/cli/diagnostics").glob("*.py") if not p.stem.startswith("_")}
    mapped = {h for _, h in COMMANDS if isinstance(h, str)}
    assert mapped <= tools, mapped - tools
    flags = {f for fl, _ in COMMANDS for f in fl}
    for expected in ("--load-workbook", "--load-bu-syllabi", "--seed-equivalencies", "--setup-folders", "--demo", "--metrics", "--intake-test"):
        assert expected in flags


def test_overrides(tmp_path):
    assert overrides_for(["--demo"]).keys() == {"imap_mail_gateway"}
    ov = overrides_for(["--reminders", "--days", "2.5"])
    assert ov["clock"].now() - __import__("datetime").datetime.now(__import__("datetime").timezone.utc) > __import__("datetime").timedelta(days=2.4)
    assert "clock" not in overrides_for(["--metrics"])
    assert "email_template_repository" in overrides_for(["--preview-packet", "TC-1", "--templates", str(tmp_path)])
    assert overrides_for(["--preview-emails"]) == {}


def test_container_wires_every_service_with_the_real_constructors():
    c = build_container(Config.load([], env={}), [])
    names = set(c.names())
    for n in ("schema_migrator", "message_processor", "mail_loop", "reminder_loop", "status_web_host", "auth_service", "dashboard_service",
              "student_portal_service", "claude_client", "decision_options", "sql_connection_factory", "packet_stage", "posting_stage"):
        assert n in names
    assert c.mail_gateway is c.imap_mail_gateway and c.file_store is c.local_file_store and c.course_matcher is c.claude_course_matcher
    assert c.status_notifier is c.status_stage and c.packet_dispatcher is c.packet_stage and c.time_provider is c.clock
    assert all(t in names for t in ALIASES.values())
    assert c.claude_options.model == "claude-haiku-5-5"
    assert Path(c.storage_options.root) == c.repo_root / "storage"
    assert isinstance(c.sql_options.connection_string, str)  # from Database:ConnectionString (empty until config.local.json sets it)
    with pytest.raises(AttributeError):
        c.nonexistent


def test_container_overrides_apply_before_dependents():
    fake = object()
    c = build_container(Config.load([], env={}), [], {"imap_mail_gateway": fake, "clock": lambda cont: "fake-clock"})
    assert c.mail_gateway is fake and c.clock == "fake-clock"


class FakeLoop(threading.Thread):
    def __init__(self, events, name):
        super().__init__(daemon=True)
        self.events, self.tag, self._e = events, name, threading.Event()

    def run(self):
        self._e.wait(5)

    def start(self):
        self.events.append(("start", self.tag))
        super().start()

    def stop(self):
        self.events.append(("stop", self.tag))
        self._e.set()


class FakeHost:
    def __init__(self, events):
        self.events = events

    def start(self):
        self.events.append(("start", "web"))

    def stop(self):
        self.events.append(("stop", "web"))


def fake_container(cfg, args=()):
    ev = []
    c = SimpleNamespace(config=Config(cfg), args=list(args), mail_loop=FakeLoop(ev, "mail"), reminder_loop=FakeLoop(ev, "reminder"),
                        status_web_host=FakeHost(ev), mail_worker=SimpleNamespace(execute=lambda: ev.append(("checks", ""))))
    return c, ev


def run_for_a_moment(c):
    stop = threading.Event()
    t = threading.Timer(0.3, stop.set)
    t.start()
    assert run_live(c, stop) == 0
    t.cancel()


def test_live_loop_default_starts_mail_and_reminder_not_web():
    c, ev = fake_container({})
    run_for_a_moment(c)
    assert ev == [("start", "mail"), ("start", "reminder"), ("stop", "reminder"), ("stop", "mail")]


def test_live_loop_web_enabled_and_loops_off():
    c, ev = fake_container({"Worker": {"RunMailLoop": "false"}, "Web": {"Enabled": "true"}})
    run_for_a_moment(c)
    assert ev == [("start", "web"), ("stop", "web")]


def test_live_loop_all_on_stops_everything():
    c, ev = fake_container({"Web": {"Enabled": True}})
    run_for_a_moment(c)
    assert [e for e in ev if e[0] == "start"] == [("start", "mail"), ("start", "reminder"), ("start", "web")]
    assert {e for e in ev if e[0] == "stop"} == {("stop", "mail"), ("stop", "reminder"), ("stop", "web")}
    assert not c.mail_loop.is_alive() and not c.reminder_loop.is_alive()


def test_checks_flag_runs_only_the_phase0_checks():
    c, ev = fake_container({"Web": {"Enabled": True}}, ["--checks"])
    assert run_live(c) == 0 and ev == [("checks", "")]


def test_keyboard_interrupt_is_graceful(monkeypatch):
    c, ev = fake_container({})

    class Stop:
        def wait(self, t):
            raise KeyboardInterrupt

    assert run_live(c, Stop()) == 0
    assert ("stop", "mail") in ev and ("stop", "reminder") in ev


def test_stop_services_survives_a_failing_stop():
    class Bad:
        def stop(self):
            raise RuntimeError("x")
    ok = []
    stop_services([SimpleNamespace(stop=lambda: ok.append(1)), Bad()])
    assert ok == [1]


def test_main_dispatches_command_and_exit_code(monkeypatch):
    seen = {}

    def fake_build(config, args, overrides):
        seen["args"], seen["overrides"] = args, overrides
        return "container"

    monkeypatch.setattr(main_mod, "build_container", fake_build)
    monkeypatch.setattr(commands, "formats", lambda c, a: seen.setdefault("ran", (c, a)) and 7)
    monkeypatch.setattr(main_mod, "COMMANDS", [(("--formats",), commands.formats)])
    assert main_mod.main(["--formats", "--Logging:LogLevel:Default=Warning"]) == 7
    assert seen["ran"][0] == "container"
    monkeypatch.setattr(main_mod, "run_live", lambda c: 0 if c == "container" else 1)
    assert main_mod.main(["--whatever"]) == 0

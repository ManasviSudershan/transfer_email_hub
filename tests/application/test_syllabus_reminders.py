import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from transfer_agent.domain.clock import FixedClock
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.data.repositories.syllabus_request_repository import OpenRequestDetail
from transfer_agent.application import syllabus_reminders as sr
from transfer_agent.application.syllabus_reminders import ReminderLoop, SyllabusReminders

from .fakes import FakeCases, FakeIdentities, FakeRules, FakeSender, FakeTemplates, TEMPLATES

from transfer_agent.data.repositories.email_template_repository import EmailTemplate

NOW = datetime(2026, 3, 20, 12, 0, tzinfo=timezone.utc)
CASE = "BU-TC-2026-0001"
TEMPLATES["syllabus_reminder"] = EmailTemplate(
    "syllabus_reminder", "{{ subject }}", "{{ first_name }}: {{ days }} days, final={{ final }}, e.g. {{ example }}: {{ for m in missing }}{{ m.code }} ({{ m.school }}) {{ end }}", None)


class Requests:
    def __init__(self, rows):
        self.rows = rows
        self.reminded = []

    def get_all_open(self):
        return self.rows

    def mark_reminded(self, case_id, level, at):
        self.reminded.append((case_id, level, at))


def request(days_old, sent=0, case=CASE, code="CS 101", school="BOSTON UNIVERSITY", rid=1):
    return OpenRequestDetail(rid, case, NOW - timedelta(days=days_old) + timedelta(hours=-1), sent, code, "Intro", school)


def make(rows, status="AWAITING_SYLLABUS", settings=None, sender=None):
    cases = FakeCases()
    cases.add(CASE, status)
    reqs = Requests(rows)
    sender = sender or FakeSender()
    ident = FakeIdentities({"s@example.edu": SenderIdentity(True, False, "U1", "Ada Lovelace", None, "s@example.edu", None)})
    return SyllabusReminders(reqs, cases, ident, FakeRules(settings), FakeTemplates(), sender, FixedClock(NOW)), reqs, cases, sender


def test_inside_the_waiting_time_nothing_happens():
    r, reqs, _, sender = make([request(2)])
    run = r.run()
    assert (run.reminded, run.escalated, run.waiting) == (0, 0, 1)
    assert run.summary == "0 reminder(s) sent, 0 case(s) sent to a person, 1 case(s) still inside their waiting time"
    assert sender.messages == [] and reqs.reminded == []


def test_first_reminder_after_five_days_lists_what_is_missing():
    r, reqs, _, sender = make([request(5)])
    run = r.run()
    assert run.reminded == 1
    msg, kind, case_id = sender.messages[0]
    assert (kind, case_id, msg.to) == ("syllabus_reminder", CASE, "s@example.edu")
    assert msg.text_body == "Ada: 5 days, final=false, e.g. CS 101: CS 101 (Boston University)"
    assert reqs.reminded == [(CASE, 1, NOW)]


def test_second_reminder_is_final_and_only_one_step_per_run():
    r, reqs, _, sender = make([request(30, sent=1)])
    run = r.run()
    assert (run.reminded, run.escalated) == (1, 0)   # a worker that was off for a month still sends only the next step
    assert "final=true" in sender.messages[0][0].text_body
    assert reqs.reminded[0][1] == 2


def test_after_the_last_reminder_the_case_goes_to_a_person():
    r, reqs, cases, sender = make([request(15, sent=2)])
    run = r.run()
    assert (run.reminded, run.escalated) == (0, 1)
    assert cases.statuses == [(CASE, "HUMAN_REVIEW")]
    assert reqs.reminded == [(CASE, 3, NOW)] and sender.messages == []


def test_a_case_a_person_already_has_is_left_alone():
    r, reqs, cases, sender = make([request(12)], status="HUMAN_REVIEW")
    assert r.run().waiting == 1 and reqs.reminded == []


def test_unsent_reminder_is_not_counted_so_the_next_run_tries_again():
    r, reqs, _, _ = make([request(6)], sender=FakeSender(sent=False))
    run = r.run()
    assert run.reminded == 0 and reqs.reminded == []


def test_only_cases_limits_the_run():
    r, reqs, _, sender = make([request(6)])
    assert r.run(["BU-TC-2026-9999"]).waiting == 0 and sender.messages == []


def test_days_come_from_rule_settings_and_bad_values_fall_back():
    r, _, _, sender = make([request(3)], settings={"syllabus.reminder_days": "2, 4", "syllabus.escalate_days": "6"})
    assert r.run().reminded == 1
    assert sr._parse_days("10,5", [1]) == [5, 10]
    assert sr._parse_days("5,x", [1]) == [1]
    assert sr._parse_days("0", [1]) == [1]
    assert sr._parse_days("", [14]) == [14]
    assert sr._parse_days(None, [5, 10]) == [5, 10]


def test_naive_database_timestamps_are_read_as_utc():
    row = OpenRequestDetail(1, CASE, datetime(2026, 3, 14, 11, 0), 0, "CS 101", "Intro", None)
    r, reqs, _, sender = make([row])
    assert r.run().reminded == 1
    assert "(Your School)" in sender.messages[0][0].text_body


def test_reminder_loop_sweeps_in_order_and_survives_a_failing_step():
    order = []

    class Step:
        def __init__(self, name, result, fail=False):
            self.name, self.result, self.fail = name, result, fail

        def _do(self, *a):
            order.append(self.name)
            if self.fail:
                raise RuntimeError("boom")
            return self.result

        run = run_pending = sweep = _do

    reminders = Step("reminders", SimpleNamespace(reminded=1, escalated=0, summary="x"))
    matching = Step("matching", "nothing waiting")
    packets = Step("packets", "case: sent")
    posting = Step("posting", SimpleNamespace(cases=0, summary="nothing"))
    evaluator = Step("evaluator", SimpleNamespace(reminded=0, escalated=0, summary=""))
    alerts = Step("alerts", 0)
    loop = ReminderLoop(reminders, matching, packets, posting, evaluator, alerts)
    loop.run_once()
    assert order == ["reminders", "matching", "packets", "posting", "evaluator", "alerts"]

    order.clear()
    matching.fail = True
    loop.run_once()   # logged, not raised
    assert order == ["reminders", "matching"]


def test_reminder_loop_thread_runs_and_stops():
    ticks = threading.Event()
    count = []

    class Step:
        def run(self, *a):
            count.append(1)
            ticks.set()
            return SimpleNamespace(reminded=0, escalated=0, summary="", cases=0)

        run_pending = lambda self: "nothing"
        sweep = lambda self: 0

    s = Step()
    loop = ReminderLoop(s, s, s, s, s, s, initial_delay_seconds=0.01, interval_seconds=0.05)
    loop.start()
    assert ticks.wait(2)
    loop.stop(join=True)
    assert not loop.is_alive()
    # stopped during the initial delay: never runs
    quiet = ReminderLoop(s, s, s, s, s, s, initial_delay_seconds=60)
    quiet.start()
    quiet.stop(join=True)
    assert not quiet.is_alive()

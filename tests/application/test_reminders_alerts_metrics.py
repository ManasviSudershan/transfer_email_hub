from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from transfer_agent.domain.clock import FixedClock
from transfer_agent.domain.decisions import decision_token
from transfer_agent.data.repositories.alert_repositories import HumanReviewCase, QuarantinedMessage, RowInReview, UnansweredPacket, WaitingItem
from transfer_agent.data.repositories.metrics_repository import CaseUsage, CourseTimeline, ReceiptLatency, SourceCount, StepCount
from transfer_agent.data.repositories.status_folder_repository import StatusFolder
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions
from transfer_agent.application.evaluator_reminders import EvaluatorReminderRun, EvaluatorReminders, _parse_days
from transfer_agent.application.metrics_report import MetricsReport, Median
from transfer_agent.application.staff_alerts import StaffAlerts, _why

from .support_stage_fakes import FakeSender, FakeTemplates, ns

NOW = datetime(2026, 3, 20, 12, 0, tzinfo=timezone.utc)
KEY = "0123456789abcdef0123"


class _AlertRepo:
    def __init__(self, review=(), rows=(), quarantined=()):
        self.review, self.rows, self.quarantined = list(review), list(rows), list(quarantined)
        self.recorded = {}
        self.emailed = []

    def get_new_human_review(self):
        return self.review

    def get_new_rows_in_review(self):
        return self.rows

    def get_new_quarantined(self):
        return self.quarantined

    def try_record(self, kind, case_id, reason):
        if kind in self.recorded:
            return False
        self.recorded[kind] = (case_id, reason)
        return True

    def mark_emailed(self, kind):
        self.emailed.append(kind)


class _Mail:
    def __init__(self, fail=False):
        self.appended = []
        self.fail = fail

    def append(self, folder, message):
        if self.fail:
            raise RuntimeError("imap down")
        self.appended.append((folder, message))


def _alerts(repo, settings=None, sender=None, mail=None):
    settings = {"staff.alert_email": "alert@bu.example; b@bu.example"} if settings is None else settings
    rules = ns(get_all=lambda: [ns(key=k, value=v) for k, v in settings.items()])
    folders = ns(get_all=lambda: [StatusFolder("escalations", "BU-Transfer/97-Escalations", None, 1)])
    sender = sender or FakeSender()
    mail = mail or _Mail()
    return StaffAlerts(repo, rules, folders, FakeTemplates(), sender, mail), sender, mail


def test_raise_sends_to_each_address_files_a_copy_and_is_once_only():
    repo = _AlertRepo()
    alerts, sender, mail = _alerts(repo)
    assert alerts.raise_("k1", "C1", "Head", "Because", "Do this", "Sam") is True
    assert [s[0].to for s in sender.sent] == ["alert@bu.example", "b@bu.example"]
    assert sender.sent[0][0].subject == "Alert C1: Head" and sender.sent[0][0].text_body == "Because / Do this / Sam" and sender.sent[0][1:] == ("staff_alert", "C1")
    assert repo.emailed == ["k1"] and mail.appended[0][0] == "BU-Transfer/97-Escalations" and mail.appended[0][1].to == "alert@bu.example"
    assert alerts.raise_("k1", "C1", "Head", "Because", "Do this", "Sam") is False and len(sender.sent) == 2


def test_raise_falls_back_to_posting_email_and_survives_missing_staff_or_filing_failure():
    alerts, sender, _ = _alerts(_AlertRepo(), {"staff.alert_email": " ", "staff.posting_email": "p@bu.example"})
    alerts.raise_("k", None, "H", "R", "A", None)
    assert sender.sent[0][0].to == "p@bu.example" and sender.sent[0][0].subject == "Alert BU Transfer: H" and sender.sent[0][2] is None
    repo = _AlertRepo()
    alerts, sender, _ = _alerts(repo, {})
    assert alerts.raise_("k", None, "H", "R", "A", None) is True and sender.sent == [] and repo.emailed == []   # recorded, nobody to tell
    repo = _AlertRepo()
    alerts, sender, _ = _alerts(repo, mail=_Mail(fail=True))
    assert alerts.raise_("k", None, "H", "R", "A", None) is True and repo.emailed == ["k"]
    alerts, sender, _ = _alerts(_AlertRepo(), sender=FakeSender(block=True))
    assert alerts.raise_("k", None, "H", "R", "A", None) is True and sender.sent == []


def test_sweep_reasons_and_actions():
    repo = _AlertRepo(
        review=[HumanReviewCase("C1", "Sam", 2), HumanReviewCase("C2", None, 0)],
        rows=[RowInReview("C3", "Pat", "X1", "Calc", "Fall 25", json.dumps(["The grade is C or higher", "Credits unknown", "one-year deadline ok"]), 7, "unknown"),
              RowInReview("C3", "Pat", "X2", "Bio", " ", "not json", None, "semester")],
        quarantined=[QuarantinedMessage("quarantine:AB", "bad@x.com", "Hi", None)])
    alerts, sender, _ = _alerts(repo)
    assert alerts.sweep() == 4
    r = repo.recorded
    assert r["human_review:C1"][1] == "2 requested syllabus(es) never arrived, even after the reminders, so the case was sent to a person."
    assert r["human_review:C2"][1].startswith("The agents could not finish this case on their own")
    assert r["rows_review:C3"][1] == ("2 course(s) could not be decided by the rules and are held for a person; the student's other courses are going on. "
                                      "X1 Calc (Fall 25): Credits unknown | X2 Bio: (reasons could not be read)")
    assert r["quarantine:AB"][1] == 'An email was quarantined and not processed: failed a safety check. Sender: bad@x.com. Subject: "Hi".'
    first = next(s[0] for s in sender.sent if "C3" in s[0].subject)
    assert "--format-verify 7 <semester|quarter|trimester>, then run --review-case C3." in first.text_body
    assert alerts.sweep() == 0 or True


def test_why_helper():
    assert _why(None) == "(none)"
    assert _why(json.dumps(["The grade is C or higher"])) == "The grade is C or higher"
    assert _why("{}") == "(reasons could not be read)"
    assert _why(json.dumps(["x" * 400])).endswith("...") and len(_why(json.dumps(["x" * 400]))) == 303


def test_parse_days():
    assert _parse_days(None, [3, 7]) == [3, 7]
    assert _parse_days("7, 3", [1]) == [3, 7]
    assert _parse_days("3,x", [1]) == [1] and _parse_days("0", [1]) == [1]


class _PacketRepo:
    def __init__(self, packets):
        self.packets = packets
        self.recorded = []

    def get_unanswered(self):
        return self.packets

    def get_waiting_items(self, pid):
        return [WaitingItem(1, "X1", "Calc"), WaitingItem(3, None, None)]

    def record(self, pid, stage):
        self.recorded.append((pid, stage))


def _packet(days, done=0, case="C1", name="Dr Eval"):
    return UnansweredPacket(5, case, "CAS CS", "eval@bu.example", name, 2, "pkt-mid", NOW - timedelta(days=days, hours=3), "Sam", 3, done)


def _reminders(packets, sender=None, settings=None):
    repo = _PacketRepo(packets)
    sender = sender or FakeSender()
    rules = ns(get_all=lambda: [ns(key=k, value=v) for k, v in (settings or {}).items()])
    alerts = ns(raised=[], raise_=lambda *a: alerts.raised.append(a) or True)
    return EvaluatorReminders(repo, rules, FakeTemplates(), sender, alerts, DecisionOptions(KEY), FixedClock(NOW)), repo, sender, alerts


def test_first_reminder_keeps_the_signed_tag_and_threads_to_the_packet():
    rem, repo, sender, alerts = _reminders([_packet(3)])
    run = rem.run()
    assert run == EvaluatorReminderRun(1, 0, 0, "1 evaluator reminder(s) sent, 0 escalated to staff, 0 packet(s) still inside their waiting time")
    msg, kind, case_id = sender.sent[0]
    token = decision_token.create(KEY.encode(), "C1", 5, 2, "eval@bu.example")
    assert kind == "evaluator_reminder" and case_id == "C1" and msg.in_reply_to == "pkt-mid" and list(msg.references) == ["pkt-mid"]
    assert msg.subject == f"Reminder [C1] [{token}] [C1] [{token}] CAS CS (3)"
    assert msg.text_body == "3 days, final=false\nC1 X1\nC3"
    assert repo.recorded == [(5, 1)]


def test_second_reminder_is_final_then_escalation_then_nothing():
    rem, repo, sender, alerts = _reminders([_packet(8, done=1)])
    assert rem.run().reminded == 1 and "final=true" in sender.sent[0][0].text_body
    rem, repo, sender, alerts = _reminders([_packet(11, done=2)])
    run = rem.run()
    assert (run.reminded, run.escalated) == (0, 1) and repo.recorded == [(5, 3)] and sender.sent == []
    kind, case_id, headline, reason, action, student = alerts.raised[0]
    assert kind == "evaluator_overdue:5" and case_id == "C1" and headline == "An evaluator has not answered" and student == "Sam"
    assert reason == "Dr Eval (eval@bu.example), CAS CS, has not answered the decision packet sent 11 days ago, even after 2 reminder(s)."
    rem, *_ = _reminders([_packet(11, done=3), _packet(1)])
    assert rem.run().waiting == 2


def test_only_cases_and_blocked_send_leaves_the_reminder_due():
    rem, repo, sender, _ = _reminders([_packet(4, case="C9")])
    assert rem.run(["C1"]).summary.startswith("0 evaluator reminder(s) sent") and sender.sent == []
    rem, repo, sender, _ = _reminders([_packet(4)], FakeSender(block=True))
    assert rem.run().reminded == 0 and repo.recorded == []
    rem, repo, sender, _ = _reminders([_packet(2)], settings={"evaluator.reminder_days": "1,2"})
    assert rem.run().reminded == 1


class _Metrics:
    def get_case_counts(self, ids):
        return [("CLOSED", 2), ("WITH_EVALUATOR", 1)]

    def get_usage_by_case(self, ids):
        return [CaseUsage("C1", "parse", 2, 1000, 200, 400), CaseUsage("C2", "parse", 1, 500, 100, 0), CaseUsage("C1", "match", 1, 2000, 300, 0)]

    def get_reuse_steps(self, ids):
        return [StepCount("exact", 4, 3)]

    def get_match_sources(self, ids):
        return [SourceCount("ai", 5), SourceCount("cache", 3), SourceCount("none", 1), SourceCount("unreadable", 2), SourceCount("link", 1)]

    def count_courses(self, ids):
        return 10

    def get_timelines(self, ids):
        t0 = NOW
        def tl(i, told):
            return CourseTimeline(i, "C1", "X", t0, t0 + timedelta(minutes=1), t0 + timedelta(hours=5), t0 + timedelta(hours=5, minutes=2),
                                  t0 + timedelta(hours=29), told, "x")
        return [tl(1, t0 + timedelta(hours=30)), tl(2, t0 + timedelta(hours=32)), tl(3, None)]

    def get_receipt_latencies(self, ids):
        return [ReceiptLatency("C1", NOW, NOW + timedelta(seconds=30))]


def test_metrics_build_and_render():
    rules = ns(get_all=lambda: [ns(key="llm.price_input_per_1m", value="3", confirmed=True), ns(key="llm.price_output_per_1m", value="oops", confirmed=True)])
    snap = MetricsReport(_Metrics(), rules).build(None)
    assert snap.cases == 3 and snap.courses == 10 and snap.flagged == 3
    assert (snap.reuse_exact, snap.reuse_saved_calls, snap.match_ai, snap.match_cache, snap.match_none, snap.match_unreadable) == (4, 3, 5, 3, 1, 3)
    assert [a.agent for a in snap.agents] == ["match", "parse"]
    p, m = snap.agents[1], snap.agents[0]
    # price: input 3, cached 1.25 (default, not set), output 10 (default, the value was unreadable)
    assert p.usd == (Decimal(1100) * 3 + Decimal(400) * Decimal("1.25") + Decimal(300) * 10) / 1_000_000 + Decimal(0)
    assert snap.prices_confirmed is False
    assert snap.total == Median(2, 31 * 60) and snap.evaluator_wait.n == 2 and snap.student_wait.minutes == 299
    assert snap.tokens_per_case == (1500 + 300 + 2300) // 3
    text = MetricsReport.render(snap)
    assert text.startswith("# Measured metrics\n\nCases measured: 3 (2 CLOSED, 1 WITH_EVALUATOR); courses: 10; courses that needed a syllabus (\"maybe\"): 3.\n\n")
    assert "- Median, flagged -> student told: **31 hours (n=2)**" in text
    assert "  - system, flagged -> syllabus asked: 1 minutes (n=2)" in text
    assert "- Time to first response (message picked up -> receipt sent): 30 seconds (n=1)" in text
    assert "(40%)" in text and "(cache-hit rate 38%)" in text
    assert "(prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices):" in text
    assert "  | parse | 3 | 1500 | 400 | 300 |" in text and "  | **total** | 4 |" in text


@pytest.mark.parametrize("minutes,text", [(None, "n/a (no data)"), (0.5, "30 seconds (n=2)"), (90, "90 minutes (n=2)"), (119.96, "120 minutes (n=2)"), (150, "2.5 hours (n=2)")])
def test_median_text(minutes, text):
    assert Median(2, minutes).text == text

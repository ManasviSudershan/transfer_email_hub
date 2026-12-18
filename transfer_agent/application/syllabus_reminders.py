"""Port of Services/SyllabusReminders.cs (SyllabusReminders, ReminderRun, ReminderLoop; OffsetTimeProvider is core.clock.OffsetClock).

Task 4.4: syllabi that have not arrived. After each reminder day (default 5 and 10) one email lists what is still missing; after the
escalation day (default 14) the case goes to a person. One step per run, so a worker that was off for a week sends one reminder, not two.
The days are calendar days counted from the oldest open request of the case, and live in rule_settings.
A reminder that could not be sent (rate limit) is not counted as sent, so the next run tries again.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from transfer_agent.domain.clock import Clock, OffsetClock  # noqa: F401  (OffsetClock replaces OffsetTimeProvider)
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.application._util import split_spaces, to_title_case

if TYPE_CHECKING:
    from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
    from transfer_agent.application.evaluator_reminders import EvaluatorReminders
    from transfer_agent.application.matching_stage import MatchingStage
    from transfer_agent.application.packet_stage import PacketStage
    from transfer_agent.application.posting_stage import PostingStage
    from transfer_agent.application.staff_alerts import StaffAlerts

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ReminderRun:
    reminded: int
    escalated: int
    waiting: int
    summary: str


def _parse_days(text: str | None, fallback: list[int]) -> list[int]:
    parts = [p.strip() for p in (text or "").split(",") if p.strip()]
    days: list[int] = []
    for s in parts:
        try:
            d = int(s)
        except ValueError:
            d = -1
        days.append(d if d > 0 else -1)
    return fallback if not days or -1 in days else sorted(days)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _school(s: str | None) -> str:
    return to_title_case((s if s is not None else "your school").lower())


class SyllabusReminders:
    def __init__(self, requests: SyllabusRequestRepository, cases: CaseRepository, identities: IdentityRepository,
                 rules: RulesConfigRepository, templates: EmailTemplateRepository, sender: "GuardedMailSender", clock: Clock) -> None:
        self._requests = requests
        self._cases = cases
        self._identities = identities
        self._rules = rules
        self._templates = templates
        self._sender = sender
        self._clock = clock

    # only_cases limits the run to those cases (used by tests, which must never remind a real student).
    def run(self, only_cases: Collection[str] | None = None) -> ReminderRun:
        settings = {r.key: r.value for r in self._rules.get_all()}
        reminder_days = _parse_days(settings.get("syllabus.reminder_days"), [5, 10])
        escalate_day = _parse_days(settings.get("syllabus.escalate_days"), [14])[-1]
        now = _utc(self._clock.now())

        reminded = escalated = waiting = 0
        groups: dict[str, list] = {}
        for r in self._requests.get_all_open():
            if only_cases is None or r.case_id in only_cases:
                groups.setdefault(r.case_id, []).append(r)
        for case_id, open_ in groups.items():
            age_days = (now - min(_utc(r.requested_at) for r in open_)).total_seconds() / 86400.0
            done = max(r.reminders_sent for r in open_)   # 0, 1, 2 reminders sent; 3 = escalated
            due = sum(1 for d in reminder_days if age_days >= d) + (1 if age_days >= escalate_day else 0)
            if due <= done:
                waiting += 1
                continue

            the_case = self._cases.find(case_id)
            if the_case is None or the_case.status != "AWAITING_SYLLABUS":   # a person already has it, or it moved on
                waiting += 1
                continue

            nxt = done + 1
            if nxt > len(reminder_days):
                self._cases.set_status(the_case.case_id, "HUMAN_REVIEW")
                self._requests.mark_reminded(the_case.case_id, nxt, now)
                log.warning("Case %s has waited %.0f days for %s syllabus(es); moved to human review.", the_case.case_id, age_days, len(open_))
                escalated += 1
                continue

            student = None if the_case.bu_id is None else self._identities.find_by_bu_id(the_case.bu_id)
            if student is None or student.email is None:
                log.warning("Case %s has no student email; no reminder sent.", the_case.case_id)
                waiting += 1
                continue

            template = self._templates.get("syllabus_reminder")
            first = split_spaces(student.name)
            rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
                "subject": the_case.thread_subject,
                "first_name": first[0] if first else "",
                "case_id": the_case.case_id,
                "days": math.floor(age_days),
                "final": nxt == len(reminder_days),
                "example": open_[0].code.strip() if open_[0].code is not None else "CS 101",
                "missing": [{"code": r.code, "title": r.title, "school": _school(r.school)} for r in open_],
            })
            references: list[str] = []
            if (the_case.student_message_id or "").strip():
                references.append(the_case.student_message_id)
            if (the_case.receipt_message_id or "").strip():
                references.append(the_case.receipt_message_id)
            sent = self._sender.send(
                OutboundMessage(student.email, rendered.subject, rendered.text, rendered.html,
                                in_reply_to=the_case.receipt_message_id or the_case.student_message_id, references=references),
                "syllabus_reminder", the_case.case_id)
            if sent.sent:
                self._requests.mark_reminded(the_case.case_id, nxt, now)
                reminded += 1
            else:
                log.warning("Reminder %s for %s was not sent: %s", nxt, the_case.case_id, sent.blocked_reason)
        return ReminderRun(reminded, escalated, waiting,
                           f"{reminded} reminder(s) sent, {escalated} case(s) sent to a person, {waiting} case(s) still inside their waiting time")


class ReminderLoop(threading.Thread):
    """Runs the reminder check and the sweeps every 15 minutes while the worker is up (first run 45 seconds after start).
    Call start() to begin and stop() to end it (stop() wakes the thread at once; pass join=True to wait for it)."""

    def __init__(self, reminders: SyllabusReminders, matching: "MatchingStage", packet_stage: "PacketStage", posting: "PostingStage",
                 evaluator_reminders: "EvaluatorReminders", staff_alerts: "StaffAlerts",
                 initial_delay_seconds: float = 45.0, interval_seconds: float = 15 * 60.0) -> None:
        super().__init__(name="ReminderLoop", daemon=True)
        self._reminders = reminders
        self._matching = matching
        self._packet_stage = packet_stage
        self._posting = posting
        self._evaluator_reminders = evaluator_reminders
        self._staff_alerts = staff_alerts
        self._initial_delay = initial_delay_seconds
        self._interval = interval_seconds
        self._stop_event = threading.Event()

    def stop(self, join: bool = False) -> None:
        self._stop_event.set()
        if join and self.is_alive() and threading.current_thread() is not self:
            self.join()

    def run_once(self) -> None:
        """One sweep, in the original order. A failure is logged and retried on the next tick."""
        try:
            run = self._reminders.run()
            if run.reminded + run.escalated > 0:
                log.info("Syllabus reminders: %s", run.summary)
            # the sweep for syllabi that arrived but got no recommendation (a model failure earlier, a restart)
            pending = self._matching.run_pending()
            if not pending.startswith("nothing"):
                log.info("Matching sweep: %s", pending)
            to_evaluators = self._packet_stage.run_pending()
            if not to_evaluators.startswith("nothing"):
                log.info("Evaluator packets: %s", to_evaluators)
            posted = self._posting.run(False, False)
            if posted.cases > 0 or "closed" in posted.summary:
                log.info("Posting list: %s", posted.summary)
            # evaluators who have not answered, then anything that needs a person (including what the reminders above just escalated)
            overdue = self._evaluator_reminders.run()
            if overdue.reminded + overdue.escalated > 0:
                log.info("Evaluator reminders: %s", overdue.summary)
            alerts_raised = self._staff_alerts.sweep()
            if alerts_raised > 0:
                log.info("Staff alerts raised: %s", alerts_raised)
        except Exception:
            log.exception("Syllabus reminder check failed; trying again in 15 minutes.")

    def run(self) -> None:
        if self._stop_event.wait(self._initial_delay):
            return
        next_tick = time.monotonic() + self._interval   # like PeriodicTimer: ticks are on a fixed grid, missed ones are skipped
        while True:
            self.run_once()
            now = time.monotonic()
            while next_tick <= now:
                next_tick += self._interval
            if self._stop_event.wait(next_tick - now):
                return

"""Port of EvaluatorReminders.cs.

Email T14: an evaluator who has not answered a packet is reminded (default after 3 and 7 days), and after 10 days Credit Evaluation staff are told (T13).
The days are calendar days since the packet was sent and live in rule_settings (evaluator.reminder_days, evaluator.escalate_days). One step per run, so a worker
that was off for a week sends one reminder, not two. The reminder keeps the signed [DEC-...] tag in its subject, so a reply to it is accepted like a reply to the packet.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Collection
from dataclasses import dataclass
from datetime import timezone

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.decisions import decision_token
from transfer_agent.data.repositories.alert_repositories import PacketReminderRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions

from transfer_agent.application.staff_alerts import StaffAlerts

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EvaluatorReminderRun:
    reminded: int
    escalated: int
    waiting: int
    summary: str


def _parse_days(text: str | None, fallback: list[int]) -> list[int]:
    parts = [p.strip() for p in (text or "").split(",") if p.strip() != ""]
    days: list[int] = []
    for s in parts:
        try:
            d = int(s)
        except ValueError:
            d = -1
        days.append(d if d > 0 else -1)
    return fallback if len(days) == 0 or -1 in days else sorted(days)


class EvaluatorReminders:
    def __init__(self, packets: PacketReminderRepository, rules: RulesConfigRepository, templates: EmailTemplateRepository, sender: GuardedMailSender,
                 alerts: StaffAlerts, decision: DecisionOptions, clock: Clock) -> None:
        self._packets = packets
        self._rules = rules
        self._templates = templates
        self._sender = sender
        self._alerts = alerts
        self._decision = decision
        self._clock = clock

    def run(self, only_cases: Collection[str] | None = None) -> EvaluatorReminderRun:
        """only_cases limits the run to those cases (used by tests, which must never remind a real evaluator)."""
        settings = {r.key: r.value for r in self._rules.get_all()}
        reminder_days = _parse_days(settings.get("evaluator.reminder_days"), [3, 7])
        escalate_day = _parse_days(settings.get("evaluator.escalate_days"), [10])[-1]
        now = self._clock.now()
        key = self._decision.key()

        reminded = escalated = waiting = 0
        for p in self._packets.get_unanswered():
            if only_cases is not None and p.case_id not in only_cases:
                continue
            sent_at = p.sent_at if p.sent_at.tzinfo is not None else p.sent_at.replace(tzinfo=timezone.utc)
            age_days = (now - sent_at).total_seconds() / 86400
            due = sum(1 for d in reminder_days if age_days >= d) + (1 if age_days >= escalate_day else 0)
            if due <= p.reminders_done:
                waiting += 1
                continue

            nxt = p.reminders_done + 1
            student = "a student" if p.student_name is None or p.student_name.strip() == "" else p.student_name
            whole_days = int(math.floor(age_days))
            if nxt > len(reminder_days):
                who = p.evaluator_email if p.evaluator_name is None or p.evaluator_name.strip() == "" else f"{p.evaluator_name} ({p.evaluator_email})"
                self._alerts.raise_(
                    f"evaluator_overdue:{p.packet_id}", p.case_id, "An evaluator has not answered",
                    f"{who}, {p.department}, has not answered the decision packet sent {whole_days} days ago, even after {len(reminder_days)} reminder(s).",
                    "Contact the evaluator, or ask another evaluator of the department. The packet is in folder 05-With-Evaluator; a decision can still be sent by replying to it.",
                    student)
                self._packets.record(p.packet_id, nxt)
                escalated += 1
                continue

            waiting_items = self._packets.get_waiting_items(p.packet_id)
            token = decision_token.create(key, p.case_id, p.packet_id, p.version, p.evaluator_email)
            original = template_renderer.render(self._templates.get("evaluator_packet").subject_template, "", None, {
                "case_id": p.case_id, "token": token, "student_name": student, "department": p.department,
                "items": [None for _ in range(p.total_items)],
            }).subject
            template = self._templates.get("evaluator_reminder")
            rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
                "case_id": p.case_id, "token": token, "student_name": student, "department": p.department,
                "evaluator_name": "colleague" if p.evaluator_name is None or p.evaluator_name.strip() == "" else p.evaluator_name,
                "days": whole_days, "final": nxt == len(reminder_days), "original_subject": original,
                "waiting": [{"label": f"C{w.item_no}", "code": w.code or "", "title": w.title or ""} for w in waiting_items],
            })
            sent = self._sender.send(OutboundMessage(p.evaluator_email, rendered.subject, rendered.text, rendered.html, in_reply_to=p.message_id,
                                                     references=[p.message_id]), "evaluator_reminder", p.case_id)
            if sent.sent:
                self._packets.record(p.packet_id, nxt)
                reminded += 1
            else:
                log.warning("Evaluator reminder %s for packet %s (%s) was not sent: %s", nxt, p.packet_id, p.case_id, sent.blocked_reason)
        return EvaluatorReminderRun(reminded, escalated, waiting,
                                    f"{reminded} evaluator reminder(s) sent, {escalated} escalated to staff, {waiting} packet(s) still inside their waiting time")

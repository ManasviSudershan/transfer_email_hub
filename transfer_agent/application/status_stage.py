"""Port of StatusStage.cs.

Tasks 7.1 and 7.6: a plain-language update for the student at every change that matters (an evaluator decision, a case settled by earlier BU decisions) and
whenever they ask. Built entirely by code from the stored states and a template in SQL Server: no model call, no tokens. The same news is never sent twice.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.rules import deadline_policy
from transfer_agent.domain.status import status_report
from transfer_agent.domain.status.status_report import BuRequirement, CourseState
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.status_repository import StatusRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.mail.template_renderer import RenderedEmail
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender

if TYPE_CHECKING:  # owned by another port (CaseSnapshot.cs); imported lazily
    from transfer_agent.application.case_snapshot import CaseSnapshot, CaseSnapshotLoader

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class StatusSendResult:
    sent: bool
    summary: str
    email: RenderedEmail | None = None


@runtime_checkable
class IStatusNotifier(Protocol):
    def send(self, case_id: str, reason: str, force: bool = False) -> StatusSendResult:
        """force: send even if the student already has this exact news (when the student asked)."""
        ...


def _s(value: object) -> str:
    return "" if value is None else str(value)


def _long_date(d) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


class StatusStage:
    def __init__(self, snapshots: "CaseSnapshotLoader", status: StatusRepository, catalog: CatalogRepository, rules: RulesConfigRepository,
                 templates: EmailTemplateRepository, sender: GuardedMailSender, clock: Clock) -> None:
        self._snapshots = snapshots
        self._status = status
        self._catalog = catalog
        self._rules = rules
        self._templates = templates
        self._sender = sender
        self._clock = clock

    def send(self, case_id: str, reason: str, force: bool = False) -> StatusSendResult:
        built = self._build(case_id, reason)
        if built is None:
            return StatusSendResult(False, "no such case or no student email")
        snap, rendered, signature = built
        if not force and self._status.last_signature(case_id) == signature:
            return StatusSendResult(False, "the student already has this news")

        the_case = snap.case
        refs: list[str] = []
        if the_case.student_message_id is not None and the_case.student_message_id.strip() != "":
            refs.append(the_case.student_message_id)
        if the_case.receipt_message_id is not None and the_case.receipt_message_id.strip() != "":
            refs.append(the_case.receipt_message_id)
        outcome = self._sender.send(OutboundMessage(snap.student.email, rendered.subject, rendered.text, rendered.html,
                                                    in_reply_to=the_case.receipt_message_id or the_case.student_message_id, references=refs),
                                    "status_update", case_id)
        if not outcome.sent:
            log.warning("Status update for %s was not sent: %s", case_id, outcome.blocked_reason)
            return StatusSendResult(False, f"status update NOT sent ({outcome.blocked_reason})", rendered)
        self._status.record_notification(case_id, signature, reason)
        return StatusSendResult(True, "status update sent", rendered)

    def preview(self, case_id: str) -> RenderedEmail | None:
        """The email as it would be sent, for a preview (--status-case without sending)."""
        built = self._build(case_id, "preview")
        return None if built is None else built[1]

    def _build(self, case_id: str, reason: str) -> "tuple[CaseSnapshot, RenderedEmail, str] | None":
        from transfer_agent.application.case_snapshot import CaseSnapshotLoader

        snap = self._snapshots.load(case_id)
        if snap is None or snap.student is None or snap.student.email is None:
            return None
        now = self._clock.now()
        today = now.date()
        titles = self._catalog.get_bu_titles()
        config = self._rules.load()
        marker = next((r.value for r in self._rules.get_all() if r.key == "program.group_c.marker"), None) or ""

        courses = [CaseSnapshotLoader.to_status_course(c, titles) for c in snap.courses]
        summary = status_report.build(courses)

        satisfied = [c.bu_course for c in courses if c.state == CourseState.Secured and c.bu_course is not None]
        pending_bu = [c.proposed_bu_course for c in snap.courses
                      if CaseSnapshotLoader.state_of(c) in (CourseState.WithEvaluator, CourseState.Reviewing, CourseState.NeedsStudent)
                      and c.proposed_bu_course is not None]
        bu_catalog = [BuRequirement(c.code, titles.get(c.code, ""), c.program, c.requirement_type) for c in self._catalog.get_bu_catalog()]
        progress = status_report.build_degree_progress(snap.student.program, bu_catalog, satisfied, pending_bu, marker)

        deadline_line = ""
        d = deadline_policy.status(snap.student.start_term, today, config)
        if d is not None:
            if d.passed:
                deadline_line = f"The one-year deadline for transfer credit ({_long_date(d.deadline)}) has passed; please contact Credit Evaluation if you have questions."
            else:
                deadline_line = (f"Deadline to finish all transfers: {_long_date(d.deadline)}{' (approximate)' if d.approximate else ''}, "
                                 f"{d.days_remaining} days from today.")

        if reason == "decision":
            intro = "A BU faculty member has made a decision on some of your courses."
        elif reason == "official":
            intro = "BU has already decided every one of your courses, so nothing more is needed from you."
        else:
            intro = "Here is where your transfer credit stands."

        template = self._templates.get("status_update")
        first = next((p for p in (snap.student.name or "").split(" ") if p != ""), "")
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "subject": snap.case.thread_subject, "first_name": first,
            "case_id": snap.case.case_id, "intro": intro, "headline": status_report.headline(summary),
            "secured_credits": status_report.credits(summary.secured_credits),
            "secured": [status_report.secured_line(c) for c in summary.secured],
            "pending": [status_report.pending_line(c, now) for c in summary.pending],
            "not_accepted": [status_report.not_accepted_line(c) for c in summary.not_accepted],
            "progress": progress, "program": snap.student.program or "", "deadline_line": deadline_line,
        })

        # what the student can see: the state of every course and the decided details (a change in any of them is news)
        sig = "|".join(f"{c.course_id}:{c.status}:{_s(c.bu_course)}:{_s(c.decision.action if c.decision else None)}:{_s(c.decision.credits if c.decision else None)}"
                       for c in sorted(snap.courses, key=lambda c: c.course_id))
        signature = hashlib.sha256(sig.encode("utf-8")).hexdigest().lower()
        return snap, rendered, signature

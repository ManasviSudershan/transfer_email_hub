"""Port of StaffAlerts.cs.

Email T13: Credit Evaluation staff are told, once per issue, when something needs a person: a case sent to human review, mail that was quarantined,
an evaluator who has not answered (EvaluatorReminders). The alert goes to staff.alert_email (or, if that is empty, staff.posting_email), and a copy is
filed in 97-Escalations.
"""
from __future__ import annotations

import json
import logging
import re

from transfer_agent.data.repositories.alert_repositories import StaffAlertRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.imail_gateway import IMailGateway
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender

log = logging.getLogger(__name__)


def _clip(s: str | None, max_len: int) -> str:
    return "(none)" if s is None or s == "" else s if len(s) <= max_len else s[:max_len] + "..."


def _why(reasons_json: str | None) -> str:
    """The reasons that explain the hold (not the routine "grade is C or higher" and deadline lines)."""
    try:
        all_reasons = json.loads(reasons_json if reasons_json is not None else "[]")
        if all_reasons is None:
            all_reasons = []
        if not isinstance(all_reasons, list) or any(not isinstance(r, str) for r in all_reasons):
            raise ValueError("not a list of strings")
        why = [r for r in all_reasons if not r.startswith("The grade ") and "one-year deadline" not in r]
        return _clip(" ".join(why if why else all_reasons), 300)
    except ValueError:
        return "(reasons could not be read)"


class StaffAlerts:
    def __init__(self, repo: StaffAlertRepository, rules: RulesConfigRepository, folders: StatusFolderRepository, templates: EmailTemplateRepository,
                 sender: GuardedMailSender, mail: IMailGateway) -> None:
        self._repo = repo
        self._rules = rules
        self._folders = folders
        self._templates = templates
        self._sender = sender
        self._mail = mail

    def sweep(self) -> int:
        """Looks for new issues and alerts staff about each; returns how many alerts were raised."""
        raised = 0
        for c in self._repo.get_new_human_review():
            if c.waiting_syllabi > 0:
                reason = f"{c.waiting_syllabi} requested syllabus(es) never arrived, even after the reminders, so the case was sent to a person."
            else:
                reason = "The agents could not finish this case on their own (for example a document that could not be read, a doubtful match, or a reply that was not clear)."
            action = "Read the case's emails (label BU-Transfer/Cases/<case id>, folder 98-Human-Review) and decide. After the cause is fixed the case can be run again with --review-case <case id>."
            if self.raise_(f"human_review:{c.case_id}", c.case_id, "A case was sent to human review", reason, action.replace("<case id>", c.case_id), c.student_name):
                raised += 1
        # Courses held for a person while the rest of the case goes on: without this, such a row would wait forever and nobody would know.
        groups: dict[str, list] = {}
        for r in self._repo.get_new_rows_in_review():
            groups.setdefault(r.case_id, []).append(r)
        for case_id, rows in groups.items():
            lines = [f"{r.code or ''} {r.title or ''}{'' if r.term is None or r.term.strip() == '' else f' ({r.term})'}: {_why(r.reasons_json)}" for r in rows]
            reason = f"{len(rows)} course(s) could not be decided by the rules and are held for a person; the student's other courses are going on. " + " | ".join(lines)
            calendar_unknown = next((r for r in rows if r.calendar == "unknown" and r.format_id is not None), None)
            if calendar_unknown is not None:
                action = (f"The transcript does not say whether its credits are semester or quarter. Confirm the school's credit system once with "
                          f"--format-verify {calendar_unknown.format_id} <semester|quarter|trimester>, then run --review-case {case_id}.")
            else:
                action = f"Check each course against the transcript (label BU-Transfer/Cases/{case_id}) and decide it with the evaluator, or correct the cause and run --review-case {case_id}."
            if self.raise_(f"rows_review:{case_id}", case_id, "Courses need a person's decision", reason, action, rows[0].student_name):
                raised += 1
        for q in self._repo.get_new_quarantined():
            reason = (f'An email was quarantined and not processed: {q.outcome if q.outcome is not None else "failed a safety check"}. '
                      f'Sender: {_clip(q.sender, 120)}. Subject: "{_clip(q.subject, 160)}".')
            action = "Look in folder 99-Quarantine. If the sender is genuine, ask them to send the email again from their registered address. Nothing from the email was processed."
            if self.raise_(q.kind, None, "An email was quarantined", reason, action, None):
                raised += 1
        return raised

    def raise_(self, kind: str, case_id: str | None, headline: str, reason: str, action: str, student: str | None) -> bool:
        """True if this issue was new. The issue is recorded first, so a failed send is not retried every cycle (the row shows emailed_at empty).
        (C# RaiseAsync; `raise` is a Python keyword, hence the trailing underscore. `raise_alert` is an alias.)"""
        if not self._repo.try_record(kind, case_id, reason):
            return False

        settings = {r.key: r.value for r in self._rules.get_all()}
        lst = settings.get("staff.alert_email")
        if lst is None or lst.strip() == "":
            lst = settings.get("staff.posting_email") or ""
        to = [p.strip() for p in re.split(r"[,;]", lst) if p.strip() != ""]
        if len(to) == 0:
            log.warning("Staff alert not emailed (no staff.alert_email or staff.posting_email set): %s %s: %s", headline, case_id, reason)
            return True

        template = self._templates.get("staff_alert")
        rendered = template_renderer.render(template.subject_template, template.text_template, template.html_template, {
            "case_id": case_id if case_id is not None else "BU Transfer", "headline": headline, "student": student or "", "reason": reason, "action": action,
        })
        any_sent = False
        for address in to:
            message = OutboundMessage(address, rendered.subject, rendered.text, rendered.html)
            result = self._sender.send(message, "staff_alert", case_id)
            if result.sent:
                any_sent = True
            else:
                log.warning("Staff alert to %s not sent: %s", address, result.blocked_reason)
        if any_sent:
            self._repo.mark_emailed(kind)
            try:
                escalations = next((f.folder_path for f in self._folders.get_all() if f.status_key == "escalations"), None)
                if escalations is not None:
                    self._mail.append(escalations, OutboundMessage(to[0], rendered.subject, rendered.text, rendered.html))
            except Exception:
                log.warning("Staff alert sent, but the copy in 97-Escalations could not be filed.", exc_info=True)
        log.warning("Staff alert (%s): %s %s. Emailed: %s", kind, headline, case_id, any_sent)
        return True

    raise_alert = raise_

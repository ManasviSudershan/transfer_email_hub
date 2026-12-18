"""Port of PostingStage.cs (with IStaffDirectory / StaffDirectory).

Tasks 7.2 and 7.3. Email cannot write to the student system, so the last step is a person's: a posting-ready CSV goes to Credit Evaluation staff, who post
it by hand and answer POSTED <case id>. That closes the case and tells the student. A case with nothing to post (every course denied) closes at once.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.decisions import posted_command
from transfer_agent.domain.equivalency.equivalency_lookup import CourseCode
from transfer_agent.domain.status import status_report
from transfer_agent.domain.status.status_report import PostingRow
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.status_repository import StatusRepository
from transfer_agent.mail import template_renderer
from transfer_agent.mail.mail_models import MailAttachment, OutboundMessage
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender

if TYPE_CHECKING:  # owned by another port (CaseSnapshot.cs); imported lazily
    from transfer_agent.application.case_snapshot import CaseSnapshot, CaseSnapshotLoader

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PostingRunResult:
    cases: int
    rows: int
    summary: str
    csv: str | None = None


@dataclass(frozen=True, slots=True)
class CloseResult:
    summary: str
    folder_key: str
    closed: Sequence[str]


@runtime_checkable
class IStaffDirectory(Protocol):
    def posting_addresses(self) -> Sequence[str]: ...

    def is_staff(self, email: str) -> bool: ...


class StaffDirectory:
    """Staff are the addresses in rule_settings 'staff.posting_email' (managed in SQL Server, comma separated)."""

    def __init__(self, rules: RulesConfigRepository) -> None:
        self._rules = rules

    def posting_addresses(self) -> list[str]:
        value = next((r.value for r in self._rules.get_all() if r.key == "staff.posting_email"), None) or ""
        parts = (p.strip().lower() for p in re.split(r"[,;]", value))
        return list(dict.fromkeys(p for p in parts if p != ""))

    def is_staff(self, email: str) -> bool:
        return email.strip().lower() in self.posting_addresses()


@dataclass(frozen=True, slots=True)
class _Gathered:
    case_id: str
    bu_id: str
    student_name: str
    rows: list[tuple[PostingRow, int]]
    snap: Any


def _first_name(name: str | None) -> str:
    return next((p for p in (name or "").split(" ") if p != ""), "")


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class PostingStage:
    def __init__(self, snapshots: "CaseSnapshotLoader", status: StatusRepository, cases: CaseRepository, catalog: CatalogRepository,
                 equivalencies: EquivalencyRepository, rules: RulesConfigRepository, staff: IStaffDirectory, templates: EmailTemplateRepository,
                 sender: GuardedMailSender, clock: Clock) -> None:
        self._snapshots = snapshots
        self._status = status
        self._cases = cases
        self._catalog = catalog
        self._equivalencies = equivalencies
        self._rules = rules
        self._staff = staff
        self._templates = templates
        self._sender = sender
        self._clock = clock

    def run(self, force: bool = False, preview: bool = False, only_cases: Collection[str] | None = None) -> PostingRunResult:
        """force: send now even if a list went out recently (a person asked for it)."""
        settings = {r.key: r.value for r in self._rules.get_all()}
        try:
            every = float(settings.get("staff.posting_every_hours", ""))
        except ValueError:
            every = 24.0
        if not force and not preview:
            last = self._status.last_batch_at()
            if last is not None and (self._clock.now() - _utc(last)).total_seconds() / 3600 < every:
                return PostingRunResult(0, 0, "the next posting list is not due yet")

        gathered: list[_Gathered] = []
        closed_now: list[str] = []
        for case_id in self._status.get_cases_ready_to_post():
            if only_cases is not None and case_id not in only_cases:
                continue
            g = self._gather(case_id)
            if g is None:
                continue
            if len(g.rows) == 0:
                # everything was denied or not eligible: nothing to post, so the case is complete
                if not preview:
                    self._close_case(g.snap, "nothing to post")
                    closed_now.append(case_id)
                continue
            gathered.append(g)
        rows = [r for g in gathered for r in g.rows]
        if len(rows) == 0:
            return PostingRunResult(0, 0, "nothing is waiting to be posted"
                                    + (f"; {len(closed_now)} case(s) with nothing to post were closed" if closed_now else ""))

        csv = status_report.posting_csv(r[0] for r in rows)
        if preview:
            return PostingRunResult(len(gathered), len(rows), "preview", csv)

        addresses = self._staff.posting_addresses()
        if len(addresses) == 0:
            return PostingRunResult(len(gathered), len(rows), "no staff address is set (rule_settings staff.posting_email)", csv)

        t = self._templates.get("posting_list")
        rendered = template_renderer.render(t.subject_template, t.text_template, t.html_template, {
            "rows": len(rows), "example": gathered[0].case_id,
            "cases": [{"case_id": g.case_id, "student": g.student_name, "bu_id": g.bu_id, "courses": len(g.rows),
                       "credits": status_report.credits(sum((r[0].bu_credits_awarded for r in g.rows), Decimal(0)))} for g in gathered],
        })
        attachment = MailAttachment(f"posting-ready-{self._clock.now().strftime('%Y-%m-%d-%H%M')}.csv", "text/csv", b"\xef\xbb\xbf" + csv.encode("utf-8"))
        message_id: str | None = None
        sent_to: list[str] = []
        for a in addresses:
            outcome = self._sender.send(OutboundMessage(a, rendered.subject, rendered.text, rendered.html, attachments=[attachment]), "posting_list", None)
            if outcome.sent:
                if message_id is None:
                    message_id = outcome.message_id
                sent_to.append(a)
            else:
                log.warning("Posting list to %s was not sent: %s", a, outcome.blocked_reason)
        if len(sent_to) == 0:
            return PostingRunResult(len(gathered), len(rows), "the posting list could not be sent", csv)

        self._status.add_batch(",".join(sent_to), message_id or "", [(r[0].case_id, r[1]) for r in rows])
        for g in gathered:
            self._cases.set_status(g.case_id, "POSTING_SENT")
        return PostingRunResult(len(gathered), len(rows),
                                f"posting list with {len(rows)} course(s) of {len(gathered)} case(s) sent to {', '.join(sent_to)}"
                                + (f"; {len(closed_now)} case(s) with nothing to post were closed" if closed_now else ""), csv)

    def close_posted(self, body: str | None, subject: str | None) -> CloseResult:
        """POSTED <case id> from staff: the case is closed and the student told."""
        ids = posted_command.parse(body, subject)
        closed: list[str] = []
        notes: list[str] = []
        for case_id in ids:
            snap = self._snapshots.load(case_id)
            if snap is None:
                notes.append(f"{case_id}: no such case")
                continue
            if snap.case.status not in ("READY_TO_POST", "POSTING_SENT"):
                notes.append(f"{case_id}: not waiting to be posted (status {snap.case.status})")
                continue
            self._close_case(snap, "posted by staff")
            closed.append(case_id)
        summary = f"{len(closed)} case(s) closed ({', '.join(closed)})" + ("; " + "; ".join(notes) if notes else "")
        return CloseResult(summary, "closed", closed)

    def _close_case(self, snap: "CaseSnapshot", why: str) -> None:
        from transfer_agent.application.case_snapshot import CaseSnapshotLoader

        self._cases.set_status(snap.case.case_id, "CLOSED")
        if snap.student is None or snap.student.email is None:
            return
        titles = self._catalog.get_bu_titles()
        courses = [CaseSnapshotLoader.to_status_course(c, titles) for c in snap.courses]
        summary = status_report.build(courses)
        t = self._templates.get("case_closed")
        rendered = template_renderer.render(t.subject_template, t.text_template, t.html_template, {
            "subject": snap.case.thread_subject, "first_name": _first_name(snap.student.name), "case_id": snap.case.case_id,
            "posted": [status_report.secured_line(c) for c in summary.secured], "posted_credits": status_report.credits(summary.secured_credits),
            "not_accepted": [status_report.not_accepted_line(c) for c in summary.not_accepted],
        })
        refs: list[str] = []
        if snap.case.student_message_id is not None and snap.case.student_message_id.strip() != "":
            refs.append(snap.case.student_message_id)
        if snap.case.receipt_message_id is not None and snap.case.receipt_message_id.strip() != "":
            refs.append(snap.case.receipt_message_id)
        outcome = self._sender.send(OutboundMessage(snap.student.email, rendered.subject, rendered.text, rendered.html,
                                                    in_reply_to=snap.case.receipt_message_id or snap.case.student_message_id, references=refs),
                                    "case_closed", snap.case.case_id)
        if not outcome.sent:
            log.warning("Closing email for %s was not sent: %s (%s)", snap.case.case_id, outcome.blocked_reason, why)

    def _gather(self, case_id: str) -> _Gathered | None:
        snap = self._snapshots.load(case_id)
        if snap is None:
            return None
        titles = self._catalog.get_bu_titles()
        already = set(self._status.get_posted_course_ids(case_id))
        student_name = snap.student.name if snap.student is not None and snap.student.name is not None else ""
        rows: list[tuple[PostingRow, int]] = []
        for c in snap.courses:
            if not (c.status in ("MATCHED", "APPROVED", "ELECTIVE") and c.course_id not in already):
                continue
            d = c.decision
            if c.status in ("ELECTIVE", "APPROVED"):
                bu_course = "ELECTIVE" if c.status == "ELECTIVE" else (c.bu_course if c.bu_course is not None else "?")
                credits = d.credits if d is not None and d.credits is not None else (c.credits_bu if c.credits_bu is not None else Decimal(0))
                approver = d.approved_by if d is not None and d.approved_by is not None else "?"
                when = d.confirmed_at if d is not None else None
                source = "evaluator decision"
            else:
                # matched by an earlier standing BU decision: name who approved that one
                bu_course = c.bu_course if c.bu_course is not None else "?"
                credits = c.credits_bu if c.credits_bu is not None else Decimal(0)
                approval = None if c.institution_id is None or c.code is None else \
                    self._equivalencies.find_approval(c.institution_id, CourseCode.normalise(c.code), c.credits_raw, bu_course)
                approver = approval.approved_by if approval is not None and approval.approved_by is not None else "standing BU decision"
                when = approval.approved_at if approval is not None else None
                source = "standing BU decision" if approval is None else f"standing BU decision #{approval.equivalency_id}"
            rows.append((PostingRow(snap.case.bu_id or "", student_name, case_id, c.school, c.code, c.title, c.term, c.credits_raw, bu_course,
                                    titles.get(bu_course), credits, "T", approver, when, source), c.course_id))
        return _Gathered(case_id, snap.case.bu_id or "", student_name, rows, snap)

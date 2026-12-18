"""In-memory fakes for the worker service tests (no database, no mail server, no model)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from transfer_agent.agents.course_matcher import MatchModelResult, MatchModelUsage
from transfer_agent.domain.matching.match_models import (
    CandidateAssessment, ModelMatch, OverlapEvidence,
)
from transfer_agent.data.repositories.case_repository import CaseRecord
from transfer_agent.data.repositories.course_repository import CourseMatchRow
from transfer_agent.data.repositories.document_repository import StoredDocument
from transfer_agent.data.repositories.email_template_repository import EmailTemplate
from transfer_agent.data.repositories.identity_repository import SenderIdentity
from transfer_agent.data.repositories.status_folder_repository import StatusFolder
from transfer_agent.data.repositories.syllabus_request_repository import ReceivedSyllabus
from transfer_agent.mail.mail_models import InboundMessage, MailAttachment, OutboundMessage


@dataclass
class SendOutcome:
    sent: bool
    message_id: str | None = None
    blocked_reason: str | None = None


class FakeSender:
    def __init__(self, sent: bool = True) -> None:
        self.sent_ok = sent
        self.messages: list[tuple[OutboundMessage, str, str | None]] = []

    def send(self, message: OutboundMessage, kind: str, case_id: str | None = None) -> SendOutcome:
        self.messages.append((message, kind, case_id))
        return SendOutcome(True, f"sent-{len(self.messages)}") if self.sent_ok else SendOutcome(False, None, "rate limit")

    @property
    def kinds(self) -> list[str]:
        return [k for _, k, _ in self.messages]


class FakeMail:
    def __init__(self) -> None:
        self.ensured: list[list[str]] = []
        self.copies: list[tuple[str, int, str]] = []
        self.moves: list[tuple[str, int, str]] = []

    def ensure_folders(self, folders) -> None:
        self.ensured.append(list(folders))

    def copy(self, folder: str, uid: int, destination: str) -> None:
        self.copies.append((folder, uid, destination))

    def move(self, folder: str, uid: int, destination: str) -> None:
        self.moves.append((folder, uid, destination))


FOLDER_KEYS = ["intake", "needs_info", "awaiting_syllabus", "matching", "with_evaluator", "decision_received", "ready_to_post", "closed",
               "human_review", "evaluator_replies", "outbound_log", "new_institution", "quarantine"]


class FakeFolders:
    def get_all(self) -> list[StatusFolder]:
        return [StatusFolder(k, f"BU-Transfer/{k}", None, i) for i, k in enumerate(FOLDER_KEYS)]


class FakeProcessed:
    def __init__(self) -> None:
        self.claimed: set[str] = set()
        self.completed: list[tuple[str, str | None, str | None, str | None]] = []

    def try_claim(self, message_id: str, sender: str | None, subject: str | None) -> bool:
        if message_id in self.claimed:
            return False
        self.claimed.add(message_id)
        return True

    def complete(self, message_id: str, routed_to: str | None, outcome: str | None, case_id: str | None = None) -> None:
        self.completed.append((message_id, routed_to, outcome, case_id))


TEMPLATES = {
    "receipt": EmailTemplate("receipt", "Received [{{ case_id }}]", "Hi {{ first_name }}, case {{ case_id }} on {{ received_date }}", None),
    "unknown_sender": EmailTemplate("unknown_sender", "{{ subject }}", "Use your registered email.", None),
    "needs_info": EmailTemplate("needs_info", "{{ subject }}", "Need a transcript ({{ reason }}).", None),
    "unsafe_file": EmailTemplate("unsafe_file", "{{ subject }}", "Refused: {{ for f in files }}{{ f }} {{ end }}", None),
    "document_issues": EmailTemplate("document_issues", "{{ subject }}", "Issues for {{ case_id }}", None),
}


class FakeTemplates:
    def get(self, key: str) -> EmailTemplate:
        return TEMPLATES[key]


class FakeIdentities:
    def __init__(self, students: dict[str, SenderIdentity] | None = None) -> None:
        self.students = students or {}

    def find(self, email: str) -> SenderIdentity:
        return self.students.get(email.strip().lower(), SenderIdentity(False, False))

    def find_by_bu_id(self, bu_id: str) -> SenderIdentity | None:
        return next((s for s in self.students.values() if s.bu_id == bu_id), None)


class FakeCases:
    def __init__(self) -> None:
        self.records: dict[str, CaseRecord] = {}
        self.statuses: list[tuple[str, str]] = []
        self.owners: dict[str, str] = {}
        self.receipts: dict[str, str] = {}
        self.next_number = 1

    def add(self, case_id: str, status: str, bu_id: str = "U1", owner: str | None = None) -> CaseRecord:
        rec = CaseRecord(case_id, bu_id, status, f"Transfer credit [{case_id}]", "m0", "", "r0")
        self.records[case_id] = rec
        if owner:
            self.owners[case_id] = owner
        return rec

    def find(self, case_id: str) -> CaseRecord | None:
        return self.records.get(case_id)

    def get_owner_email(self, case_id: str) -> str | None:
        return self.owners.get(case_id)

    def set_status(self, case_id: str, status: str) -> None:
        self.statuses.append((case_id, status))
        r = self.records.get(case_id)
        if r is not None:
            self.records[case_id] = CaseRecord(r.case_id, r.bu_id, status, r.thread_subject, r.student_message_id, r.student_references,
                                               r.receipt_message_id, r.created_at)

    def reserve_case_id(self, year: int) -> str:
        n = self.next_number
        self.next_number += 1
        return f"BU-TC-{year}-{n:04d}"

    def insert(self, c: CaseRecord) -> None:
        self.records[c.case_id] = c

    def set_receipt_message_id(self, case_id: str, message_id: str) -> None:
        self.receipts[case_id] = message_id


class FakeDocuments:
    def __init__(self) -> None:
        self.recorded: list[Any] = []
        self.stored_hashes: set[tuple[str, str]] = set()
        self.content: list[tuple[int, str, str | None]] = []
        self.kinds: list[tuple[int, str]] = []
        self.stored: list[StoredDocument] = []

    def record(self, d) -> int:
        self.recorded.append(d)
        if d.status == "stored":
            self.stored_hashes.add((d.case_id, d.sha256))
        return len(self.recorded)

    def has_stored(self, case_id: str, sha256: str) -> bool:
        return (case_id, sha256) in self.stored_hashes

    def set_content(self, doc_id: int, status: str, reason: str | None) -> None:
        self.content.append((doc_id, status, reason))

    def set_kind(self, doc_id: int, kind: str) -> None:
        self.kinds.append((doc_id, kind))

    def get_stored(self, case_id: str) -> list[StoredDocument]:
        return list(self.stored)


class FakeFiles:
    def __init__(self, contents: dict[str, bytes] | None = None) -> None:
        self.saved: list[tuple[str, str, str]] = []
        self.contents = contents or {}

    def save(self, case_id: str, sha256: str, file_name: str, content: bytes) -> str:
        path = f"cases/{case_id}/{sha256[:12]}_{file_name}"
        self.saved.append((case_id, sha256, file_name))
        self.contents[path] = content
        return path

    def read(self, relative_path: str) -> bytes:
        return self.contents[relative_path]


def message(subject: str = "Hello", from_address: str = "student@example.edu", attachments: list[MailAttachment] | None = None,
            body: str = "", uid: int = 7, message_id: str = "msg-1", headers: dict[str, str] | None = None) -> InboundMessage:
    return InboundMessage(
        folder="INBOX", uid=uid, message_id=message_id, in_reply_to=None, references=["ref-1"], from_address=from_address, from_name=None,
        to=["agent@example.edu"], subject=subject, date=datetime(2026, 3, 5, 12, 0, tzinfo=timezone.utc), text_body=body, html_body=None,
        headers=headers if headers is not None else {"Authentication-Results": "mx.example.com; spf=pass; dkim=pass"},
        attachments=attachments or [])


def pdf(name: str = "transcript.pdf", content: bytes = b"%PDF-1.4 fake") -> MailAttachment:
    return MailAttachment(name, "application/pdf", content)


# ------- matching stage fakes

def match_row(course_id: int, code: str = "CS 101", status: str = "SYLLABUS_RECEIVED", institution_id: str | None = "I1", case_id: str = "BU-TC-2026-0001",
              title: str | None = "Intro", doc_id: int = 1) -> CourseMatchRow:
    return CourseMatchRow(course_id, case_id, doc_id, course_id, institution_id, code, title, Decimal(3), "eligible", Decimal(4), status, None, None, None, None)


class FakeCourses:
    def __init__(self, rows: list[CourseMatchRow]) -> None:
        self.rows = rows
        self.statuses: dict[int, str] = {}

    def get_for_matching(self, case_id: str) -> list[CourseMatchRow]:
        import dataclasses
        return [dataclasses.replace(r, status=self.statuses.get(r.course_id, r.status)) for r in self.rows if r.case_id == case_id]

    def set_status(self, course_id: int, status: str) -> None:
        self.statuses[course_id] = status


class FakeRequests:
    def __init__(self, received: dict[int, ReceivedSyllabus], unmatched_cases: list[str] | None = None) -> None:
        self.received = received
        self.unmatched_cases = unmatched_cases or []

    def get_received(self, case_id: str) -> list[ReceivedSyllabus]:
        return list(self.received.values())

    def get_cases_with_unmatched(self) -> list[str]:
        return self.unmatched_cases


class FakeRules:
    def __init__(self, settings: dict[str, str] | None = None) -> None:
        from transfer_agent.data.repositories.rules_config_repository import RuleSettingRow
        self._rows = [RuleSettingRow(k, v, True, None, None) for k, v in (settings or {}).items()]

    def get_all(self):
        return self._rows


class FakeBu:
    def __init__(self, corpus: list) -> None:
        self.corpus = corpus

    def get_corpus(self, marker: str) -> list:
        return self.corpus

    def get_catalog_version(self) -> str:
        return "v1"


class FakeEquivalencies:
    def get_suggested(self, institution_id: str) -> list:
        return []


class FakeMatches:
    def __init__(self) -> None:
        self.saved: list[Any] = []
        self.cache: dict[str, str] = {}

    def get_cached(self, key: str) -> str | None:
        return self.cache.get(key)

    def save_cache(self, key: str, json: str, model: str | None) -> None:
        self.cache[key] = json

    def save(self, r) -> None:
        self.saved.append(r)


class FakeMatcher:
    def __init__(self, model: ModelMatch | None = None) -> None:
        self.calls = 0
        self.model = model

    def compare(self, input) -> MatchModelResult:
        self.calls += 1
        model = self.model or ModelMatch([], "elective", None, [], "low", [], "none")
        return MatchModelResult(model, MatchModelUsage("fake-model", 10, 5, 0, timedelta(milliseconds=12)), '{"recommendation":"elective"}')


__all__ = ["CandidateAssessment", "OverlapEvidence"]

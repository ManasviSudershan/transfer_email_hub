"""Port of Services/FormatMemory.cs.

Parsing with a memory of transcript templates (SQL Server, table transcript_formats):
  known template  -> its notes go to the model as advisory hints, and the counts are updated;
  unseen template -> the model's description of it is cleaned, checked against the document and stored as UNVERIFIED,
                     together with an unverified institution row (plan R5b), for staff to confirm once.
A stored template only ever steers where the model looks. Every value is still checked against the document, and a remembered
calendar counts only after staff verified the format.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from transfer_agent.agents.transcript_parser import ParseOutcome, TranscriptParser
from transfer_agent.domain.formats import format_matcher
from transfer_agent.domain.formats.format_signature import StoredFormat
from transfer_agent.domain.parsing import parse_validator
from transfer_agent.domain.parsing.parse_validator import ParseReport
from transfer_agent.data.repositories.format_repository import FormatRepository


class FormatKind(Enum):
    Known = 0
    New = 1
    NotStored = 2


@dataclass(frozen=True, slots=True)
class MemoryResult:
    """kind says what happened to the template: recognised from memory, learned and stored now, or not stored (issues says why)."""
    outcome: ParseOutcome
    report: ParseReport
    kind: FormatKind
    format: StoredFormat | None
    effective_calendar: str
    issues: Sequence[str]


class FormatMemory:
    def __init__(self, formats: FormatRepository, parser: TranscriptParser) -> None:
        self._formats = formats
        self._parser = parser

    def parse(self, document_text: str, sha256: str | None = None) -> MemoryResult:
        known = self._formats.get_all()
        matched = format_matcher.match(known, document_text)

        outcome = self._parser.parse(document_text, format_matcher.to_hints(matched))
        report = parse_validator.validate(outcome.transcript, document_text)
        t = outcome.transcript

        if matched is not None:
            self._formats.touch(matched.format_id, report.needs_review)
            return MemoryResult(outcome, report, FormatKind.Known, matched, format_matcher.effective_calendar(t.calendar, matched), [])

        # Only a document that really is a transcript with courses teaches us a template.
        if t.document_type.lower() != "transcript" or len(t.courses) == 0 or not (t.institution or "").strip():
            return MemoryResult(outcome, report, FormatKind.NotStored, None, t.calendar,
                                ["not a readable transcript, so no template was learned from it"])

        clean = format_matcher.sanitize(t.format, t.institution, document_text)
        if clean.signature is None:
            return MemoryResult(outcome, report, FormatKind.NotStored, None, t.calendar, clean.issues)

        institution_id, institution_name = self._formats.find_or_create_institution(t.institution)
        stored = self._formats.insert(institution_id, format_matcher.fingerprint(institution_name, clean.signature), clean.signature,
                                      t.calendar, sha256, outcome.usage.model)
        return MemoryResult(outcome, report, FormatKind.New, stored, format_matcher.effective_calendar(t.calendar, None), clean.issues)

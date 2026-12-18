"""Port of Formats/FormatSignature.cs: the TEMPLATE of a transcript, never its content."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FormatSignature:
    column_headers: list[str]       # the course-table headings as printed, in order
    credit_label: str | None        # "Credits", "Qtr Units", "ECTS"
    term_style: str | None          # one printed example, e.g. "Fall Semester 2025", "FA22", "2023/24"
    grade_style: str | None         # "letter grades A-F", "percentage marks", "1.0-5.0, 1.0 best"
    page_columns: int               # 1, 2 or 3 text columns on the page
    multi_page: bool
    notes: str | None               # one short sentence about anything unusual


class FormatStatus:
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    RETIRED = "retired"


@dataclass(frozen=True, slots=True)
class StoredFormat:
    """A format remembered in the database (table transcript_formats)."""
    format_id: int
    institution_id: str
    institution_name: str
    fingerprint: str
    status: str
    calendar: str | None            # semester | quarter | trimester | other; trusted only when status is verified
    signature: FormatSignature
    times_seen: int
    times_flagged: int

    @property
    def label(self) -> str:
        return f"F-{self.format_id:04d}"

    @property
    def verified(self) -> bool:
        return self.status == FormatStatus.VERIFIED


@dataclass(frozen=True, slots=True)
class FormatHints:
    """What a known format tells the parser. Advisory only: the document is always the source of truth."""
    institution: str
    calendar: str | None
    column_headers: list[str]
    credit_label: str | None
    term_style: str | None
    grade_style: str | None
    notes: str | None

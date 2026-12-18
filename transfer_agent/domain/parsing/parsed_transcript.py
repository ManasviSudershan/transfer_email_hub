"""Port of Parsing/ParsedTranscript.cs. Everything is kept exactly as printed (credits are NOT converted here)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from transfer_agent.domain.formats.format_signature import FormatSignature


@dataclass(frozen=True, slots=True)
class FieldConfidence:
    """How sure the model says it is that the value is exactly what the document prints (0 to 1). A missing value has confidence 0."""
    code: float
    title: float
    credits: float
    grade: float
    term: float


@dataclass(frozen=True, slots=True)
class ParsedCourse:
    code: str | None
    title: str | None
    credits: Decimal | None
    grade: str | None
    term: str | None
    confidence: FieldConfidence
    credits_earned: Decimal | None = None
    result: str | None = None
    source: str | None = None       # "institution" | "transfer" | "exam"


@dataclass(frozen=True, slots=True)
class ParsedTranscript:
    document_type: str              # transcript | syllabus | other
    document_type_confidence: float
    institution: str | None
    institution_confidence: float
    calendar: str                   # semester | quarter | trimester | other | unknown
    calendar_confidence: float
    student_name: str | None
    student_name_confidence: float
    student_id: str | None
    courses: list[ParsedCourse]
    format: FormatSignature | None = None

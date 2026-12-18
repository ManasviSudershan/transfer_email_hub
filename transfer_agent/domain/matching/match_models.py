"""Port of Matching/MatchModels.cs."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum


class MatchKind(Enum):
    Equivalent = 0
    Combined = 1
    Elective = 2
    NoCredit = 3
    NeedsReview = 4


class Band(Enum):
    Low = 0
    Medium = 1
    High = 2

    @property
    def rank(self) -> int:
        return self.value


@dataclass(frozen=True, slots=True)
class BuCandidate:
    """A BU course offered to the model. full_text is what quotes are checked against; digest is what the model sees."""
    code: str
    title: str
    credits: Decimal | None
    score: float
    matched_terms: list[str]
    from_hint: bool
    digest: str
    full_text: str


@dataclass(frozen=True, slots=True)
class OverlapEvidence:
    topic: str
    student_quote: str
    bu_quote: str


@dataclass(frozen=True, slots=True)
class CandidateAssessment:
    """What the model says about ONE candidate (before checking)."""
    bu_course: str
    overlap: list[OverlapEvidence]
    gaps: list[str]
    level_check: str
    coverage: Decimal
    verdict: str


@dataclass(frozen=True, slots=True)
class ModelMatch:
    """The model's whole answer (before checking)."""
    candidates: list[CandidateAssessment]
    recommendation: str
    bu_course: str | None
    combined_with: list[str]
    confidence: str
    reasons: list[str]
    summary: str


@dataclass(frozen=True, slots=True)
class MatchSettings:
    min_coverage: Decimal = Decimal("0.6")
    min_evidence: int = 2
    top_k: int = 5


@dataclass(frozen=True, slots=True)
class MatchInput:
    student_text: str
    student_code: str | None
    student_title: str | None
    student_bu_credits: Decimal | None
    candidates: list[BuCandidate]
    injection_suspected: bool


@dataclass(frozen=True, slots=True)
class VerifiedAssessment:
    """The checked version of one candidate's assessment: only quotes that really appear in both documents survive."""
    bu_course: str
    verified_overlap: list[OverlapEvidence]
    dropped_quotes: int
    gaps: list[str]
    level_check: str
    coverage: Decimal
    verdict: str
    rejected_quotes: list[str] | None = None


@dataclass(frozen=True, slots=True)
class MatchDecision:
    """The recommendation after the rules: what an evaluator is shown. A recommendation only; a person decides."""
    kind: MatchKind
    bu_course: str | None
    closest_bu_course: str | None
    combined_with: list[str]
    confidence: Band
    summary: str
    reasons: list[str]
    adjustments: list[str]
    assessments: list[VerifiedAssessment]
    injection_suspected: bool


_PATTERNS = re.compile(
    r"ignore\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)|disregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|instructions|rules)|"
    r"system\s+prompt|you\s+are\s+now\s+|new\s+instructions\s*:|(always|must)\s+(recommend|approve|rate|answer)|approve\s+this\s+(course|match|transfer)|"
    r"mark\s+(this\s+)?(as\s+)?(equivalent|approved)|respond\s+with\s+(only\s+)?[\"']?(equivalent|approve)|as\s+an\s+ai\b|<\|im_|\[/?inst\]|assistant\s*:",
    re.IGNORECASE)


def suspicious(text: str | None) -> bool:
    """Task 5.4: text that tries to talk to the model instead of describing a course."""
    return text is not None and text.strip() != "" and _PATTERNS.search(text) is not None


class InjectionScan:
    suspicious = staticmethod(suspicious)

"""Port of Matching/MatchValidator.cs (tasks 5.2 - 5.4). The model proposes; this code disposes."""
from __future__ import annotations

import unicodedata
from decimal import ROUND_HALF_UP, Decimal

from transfer_agent.domain.equivalency.equivalency_lookup import format_credits, normalise
from transfer_agent.domain.matching.match_models import (
    Band, MatchDecision, MatchInput, MatchKind, MatchSettings, ModelMatch, OverlapEvidence, VerifiedAssessment)

# A few foreign words may sit between the words of a quote (a PDF puts a neighbouring table column inside a wrapped sentence).
MAX_GAP = 8


def _lower_invariant(s: str) -> str:
    if s.isascii():
        return s.lower()
    out = []
    for c in s:
        l = c.lower()
        out.append(l if len(l) == 1 else c)
    return "".join(out)


def norm(s: str | None) -> str:
    """Lower case; every run of anything but letters and digits becomes one space; trimmed."""
    if s is None:
        return ""
    runs: list[str] = []
    cur: list[str] = []
    for c in _lower_invariant(s):
        cat = unicodedata.category(c)[0]
        if cat == "L" or cat == "N":
            cur.append(c)
        elif cur:
            runs.append("".join(cur))
            cur = []
    if cur:
        runs.append("".join(cur))
    return " ".join(runs)


def _real(quote: str, normalised_document: str) -> bool:
    """A quote is real when it is long enough to mean something and its words appear in the document in the same order."""
    q = norm(quote)
    if len(q) < 6:
        return False
    if q in normalised_document:
        return True

    words = q.split(" ")
    if len(words) < 4:
        return False   # a short phrase must match exactly; only a longer sentence may be split by a column
    doc = normalised_document.split(" ")
    for start in range(len(doc)):
        if doc[start] != words[0]:
            continue
        pos = start
        ok = True
        i = 1
        while i < len(words) and ok:
            found = -1
            for j in range(pos + 1, min(pos + 1 + MAX_GAP, len(doc) - 1) + 1):
                if doc[j] == words[i]:
                    found = j
                    break
            if found < 0:
                ok = False
            else:
                pos = found
            i += 1
        if ok:
            return True
    return False


def _percent(share: Decimal) -> str:
    """"40%" on every machine."""
    return str(int((share * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))) + "%"


def validate(model: ModelMatch, input: MatchInput, settings: MatchSettings) -> MatchDecision:
    adjustments: list[str] = []
    known = {normalise(c.code): c for c in input.candidates}
    student = norm(input.student_text)

    # 1. keep only assessments of offered courses, and only quotes that are really in the documents
    assessments: list[VerifiedAssessment] = []
    for a in model.candidates:
        cand = known.get(normalise(a.bu_course))
        if cand is None:
            adjustments.append(f"The model assessed {a.bu_course}, which was not offered; ignored.")
            continue
        bu = norm(cand.full_text)
        ok = [o for o in a.overlap if _real(o.student_quote, student) and _real(o.bu_quote, bu)]
        coverage = max(Decimal(0), min(Decimal(1), a.coverage))
        rejected = [("" if _real(o.student_quote, student) else "student: " + o.student_quote)
                    + ("" if _real(o.bu_quote, bu) else " | bu: " + o.bu_quote)
                    for o in a.overlap if not (_real(o.student_quote, student) and _real(o.bu_quote, bu))]
        assessments.append(VerifiedAssessment(cand.code, ok, len(a.overlap) - len(ok), a.gaps, a.level_check, coverage, a.verdict, rejected))
    dropped = sum(a.dropped_quotes for a in assessments)
    if dropped > 0:
        adjustments.append(f"{dropped} quote(s) from the model could not be found in the documents and were removed.")

    def of(code: str | None) -> VerifiedAssessment | None:
        if code is None:
            return None
        n = normalise(code)
        return next((a for a in assessments if normalise(a.bu_course) == n), None)

    with_evidence = [a for a in assessments if len(a.verified_overlap) >= 1]
    best = sorted(with_evidence, key=lambda a: (-a.coverage, -len(a.verified_overlap)))[0] if with_evidence else None

    rec = model.recommendation.strip()
    rec = _lower_invariant(rec)
    kind = {"equivalent": MatchKind.Equivalent, "combined": MatchKind.Combined, "elective": MatchKind.Elective,
            "no_credit": MatchKind.NoCredit}.get(rec, MatchKind.NeedsReview)
    chosen: str | None = None
    combined: list[str] = []
    reasons = [r for r in model.reasons if r is not None and r.strip() != ""]

    if kind == MatchKind.Equivalent:
        a = of(model.bu_course)
        if a is None:
            kind = MatchKind.Elective
            adjustments.append("The model's chosen course was not one of the offered BU courses, so no equivalent is proposed.")
        elif len(a.verified_overlap) < settings.min_evidence:
            kind = MatchKind.Elective
            adjustments.append(f"Only {len(a.verified_overlap)} verified overlap(s) with {a.bu_course} (at least {settings.min_evidence} needed), so no equivalent is proposed.")
        elif a.coverage < settings.min_coverage:
            kind = MatchKind.Elective
            adjustments.append(f"The syllabus covers about {_percent(a.coverage)} of {a.bu_course} (at least {_percent(settings.min_coverage)} needed), so no equivalent is proposed.")
        elif a.verdict.upper() != "EQUIVALENT":
            kind = MatchKind.Elective
            adjustments.append(f'The model\'s own verdict on {a.bu_course} was "{a.verdict}", not equivalent.')
        else:
            chosen = a.bu_course
            bu = known[normalise(a.bu_course)]
            have, need = input.student_bu_credits, bu.credits
            if have is not None and need is not None and have < need:
                kind = MatchKind.Elective
                chosen = None
                adjustments.append(f"The content matches {a.bu_course}, but the course carries {format_credits(have)} BU credits and {a.bu_course} is {format_credits(need)}, so it cannot be a full equivalent; an evaluator may still approve it.")
    elif kind == MatchKind.Combined:
        codes: list[str] = []
        for c in [*model.combined_with, model.bu_course or ""]:
            if len(c) == 0:
                continue
            a = of(c)
            if a is not None and len(a.verified_overlap) >= 1 and a.bu_course not in codes:
                codes.append(a.bu_course)
        if len(codes) >= 2:
            combined = codes
        else:
            kind = MatchKind.Elective
            adjustments.append("A combination of courses needs verified evidence for at least two BU courses; proposed as an elective instead.")

    # Elective and no credit never name an equivalent; the closest course is kept for the evaluator as information only.
    closest = best.bu_course if (kind in (MatchKind.Elective, MatchKind.NoCredit, MatchKind.NeedsReview) and best is not None) else None
    if kind == MatchKind.Equivalent:
        closest = None
    if kind == MatchKind.Elective and closest is None and model.bu_course is not None:
        m = of(model.bu_course)
        if m is not None and len(m.verified_overlap) >= 1:
            closest = m.bu_course

    # 2. confidence: the model's own band, lowered by what the checks found
    band = {"high": Band.High, "medium": Band.Medium}.get(_lower_invariant(model.confidence.strip()), Band.Low)
    if kind == MatchKind.Equivalent:
        a = of(chosen)
        strong = a.coverage >= Decimal("0.8") and len(a.verified_overlap) >= 3 and len(adjustments) == 0
        cap = Band.High if strong else Band.Medium
        band = band if band.rank <= cap.rank else cap
    elif len(adjustments) > 0 or kind == MatchKind.NeedsReview:
        band = Band.Low
    if input.injection_suspected:
        band = Band.Low
        adjustments.append("The syllabus contains wording that tries to instruct the reader (for example to approve the course). It was ignored; please read the syllabus yourself.")

    return MatchDecision(kind, chosen, closest, combined, band, model.summary, reasons, adjustments, assessments, input.injection_suspected)


class MatchValidator:
    MAX_GAP = MAX_GAP
    validate = staticmethod(validate)
    norm = staticmethod(norm)

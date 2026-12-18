"""Port of Matching/CandidateRetriever.cs: the BU courses most like a student's syllabus (BM25 over the official BU syllabus text)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from transfer_agent.domain.equivalency.equivalency_lookup import format_credits, normalise
from transfer_agent.domain.matching import syllabus_sections
from transfer_agent.domain.matching.match_models import BuCandidate
from transfer_agent.domain.matching.text_search import Bm25Index

# Below this BM25 score nothing in the BU catalogue resembles the course (History of Jazz tops out near 14, real matches score 90+).
MIN_SCORE = 25.0


@dataclass(frozen=True, slots=True)
class BuCorpusEntry:
    """One BU course as the retriever sees it. text is the official BU syllabus, else the bulletin description and outcomes."""
    code: str
    title: str
    credits: Decimal | None
    text: str
    bu_only: bool
    official_syllabus: bool


def retrieve(corpus: list[BuCorpusEntry], student_text: str, student_title: str | None, hint_codes: Iterable[str],
             top_k: int = 6, min_score: float = MIN_SCORE) -> list[BuCandidate]:
    offered = [c for c in corpus if not c.bu_only]
    by_code = {normalise(c.code): c for c in offered}

    index = Bm25Index()
    for c in offered:
        index.add(c.code, f"{c.title} {c.title} {syllabus_sections.digest(c.text)}")

    st = student_title or ""
    query = f"{st} {st} {syllabus_sections.digest(student_text, None, 6000)}"
    hits = [h for h in index.search(query, top_k) if len(h.matched_terms) >= 1]
    # nothing resembles the course: no candidates, so no model call and no forced match (task 5.3)
    if hits and hits[0].score < min_score:
        hits = []

    result: list[BuCandidate] = []
    for h in hits:
        c = by_code[normalise(h.id)]
        result.append(BuCandidate(c.code, c.title, c.credits, h.score, h.matched_terms, False,
                                  syllabus_sections.digest(c.text, f"{c.code} {c.title} ({format_credits(c.credits)} credits)"), c.text))
    for hint in dict.fromkeys(normalise(h) for h in hint_codes):
        c = by_code.get(hint)
        if any(normalise(r.code) == hint for r in result) or c is None:
            continue
        result.append(BuCandidate(c.code, c.title, c.credits, 0.0, [], True,
                                  syllabus_sections.digest(c.text, f"{c.code} {c.title} ({format_credits(c.credits)} credits)"), c.text))
    return result


class CandidateRetriever:
    MIN_SCORE = MIN_SCORE
    retrieve = staticmethod(retrieve)

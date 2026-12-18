"""Port of Matching/TextSearch.cs: BM25 keyword retrieval over the BU course texts (no model call, no cost)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SearchHit:
    id: str
    score: float
    matched_terms: list[str]


_STOP = frozenset([
    "the", "and", "for", "are", "with", "that", "this", "from", "will", "have", "has", "their", "they", "them", "can", "not", "but", "all", "any", "may", "such", "each",
    "into", "also", "than", "then", "these", "those", "which", "who", "what", "when", "where", "how", "its", "our", "your", "you", "use", "used", "using", "including",
    "include", "includes", "course", "courses", "student", "students", "week", "weeks", "class", "classes", "credit", "credits", "unit", "units", "fall", "spring",
    "winter", "summer", "semester", "quarter", "term", "exam", "exams", "final", "midterm", "grade", "grading", "grades", "page", "required", "syllabus", "topics",
    "topic", "outcome", "outcomes", "upon", "able", "should", "would", "about", "both", "one", "two", "three", "per", "see", "web", "online", "office", "hours",
])

_WORD = re.compile(r"[a-z0-9]+")


def _lower_invariant(s: str) -> str:
    if s.isascii():
        return s.lower()
    out = []
    for c in s:
        l = c.lower()
        out.append(l if len(l) == 1 else c)
    return "".join(out)


def _stem(w: str) -> str:
    if len(w) > 5 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 6 and w.endswith("ing"):
        return w[:-3]
    if len(w) > 5 and w.endswith("ed"):
        return w[:-2]
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def tokens(text: str | None) -> list[str]:
    """Lower case, letters and digits only, light stemming (plural / -ing / -ed), no stop words, no bare numbers."""
    result: list[str] = []
    if text is None or text.strip() == "":
        return result
    for m in _WORD.finditer(_lower_invariant(text)):
        word = m.group(0)
        t = _stem(word)
        if len(t) >= 3 and t not in _STOP and word not in _STOP and not t.isdigit():
            result.append(t)
    return result


class Tokenizer:
    tokens = staticmethod(tokens)


class Bm25Index:
    K1 = 1.4
    B = 0.75

    def __init__(self) -> None:
        self._docs: list[tuple[str, dict[str, int], int]] = []
        self._df: dict[str, int] = {}
        self._avg_len = 0.0

    def add(self, id: str, text: str) -> None:
        toks = tokens(text)
        tf: dict[str, int] = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        for t in tf:
            self._df[t] = self._df.get(t, 0) + 1
        self._docs.append((id, tf, len(toks)))
        self._avg_len = sum(d[2] for d in self._docs) / len(self._docs)

    def search(self, query: str, k: int) -> list[SearchHit]:
        q: dict[str, int] = {}
        for t in tokens(query):
            q[t] = q.get(t, 0) + 1
        n = len(self._docs)
        k1, b = self.K1, self.B
        hits: list[SearchHit] = []
        for doc_id, tf, length in self._docs:
            score = 0.0
            matched: list[tuple[str, float]] = []
            for term, q_count in q.items():
                f = tf.get(term)
                if f is None:
                    continue
                df = self._df[term]
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                part = idf * (f * (k1 + 1)) / (f + k1 * (1 - b + b * length / max(self._avg_len, 1))) * (1 + math.log(q_count))
                score += part
                matched.append((term, part))
            if score > 0:
                top = sorted(matched, key=lambda m: -m[1])[:8]
                hits.append(SearchHit(doc_id, score, [m[0] for m in top]))
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits[:k]

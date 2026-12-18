"""Port of Parsing/NameMatcher.cs: compares the name on a document with the name in the admission record."""
from __future__ import annotations

import unicodedata
from enum import Enum


class NameMatch(Enum):
    Match = 0          # the first name and the surname of the record are both on the document
    Likely = 1        # the surname matches and the first name is only an initial or a prefix
    Mismatch = 2    # a different person, as far as the names can tell
    Missing = 3      # the document prints no name


_TITLES = frozenset(["jr", "sr", "ii", "iii", "iv", "phd", "dr", "mr", "ms", "mrs", "mx"])


def _has(doc: list[str], part: str) -> bool:
    """A name part is on the document as a word, or as two or three adjacent pieces that join up to it."""
    if part in doc:
        return True
    for i in range(len(doc)):
        n = 2
        while n <= 3 and i + n <= len(doc):
            if "".join(doc[i:i + n]) == part:
                return True
            n += 1
    return False


def _fold(s: str) -> str:
    out: list[str] = []
    for c in unicodedata.normalize("NFD", s):
        cat = unicodedata.category(c)
        if cat == "Mn":
            continue                                   # accents
        if c in "'’`":
            continue                                   # O'Brien is one word: obrien
        if cat[0] == "L":
            l = c.lower()
            out.append(l if len(l) == 1 else c)
        else:
            out.append(" ")                            # hyphens, dots and digits separate words
    # letters that decomposition leaves alone
    return "".join(out).replace("ß", "ss").replace("ø", "o").replace("đ", "d").replace("ł", "l").replace("æ", "ae")


def tokens(name: str | None) -> list[str]:
    """"Lee, Jordan A." -> [jordan, a, lee]; accents and hyphens are folded; titles and suffixes are dropped."""
    if name is None or name.strip() == "":
        return []
    text = name.strip()
    comma = text.find(",")
    if 0 < comma < len(text) - 1:
        text = text[comma + 1:] + " " + text[:comma]   # surname first
    return [t for t in _fold(text).split(" ") if t and t not in _TITLES]


def compare(record_name: str, document_name: str | None) -> NameMatch:
    record = tokens(record_name)
    doc = tokens(document_name)
    if len(doc) == 0:
        return NameMatch.Missing
    if len(record) == 0:
        return NameMatch.Mismatch

    first = record[0]
    surname = record[-1]
    if len(record) == 1:
        return NameMatch.Match if _has(doc, first) else NameMatch.Mismatch
    if not _has(doc, surname):
        return NameMatch.Mismatch           # the surname must be there, whatever the first name
    if _has(doc, first):
        return NameMatch.Match

    # surname matches, first name does not appear in full: an initial ("J." for Jordan) or a clear prefix ("Jon" for Jonathan)
    others = [t for t in doc if t != surname and t not in surname]
    initial_only = any(len(t) == 1 and t[0] == first[0] for t in others)
    prefix = any(len(t) >= 3 and (first.startswith(t) or t.startswith(first)) for t in others)
    return NameMatch.Likely if initial_only or prefix else NameMatch.Mismatch


class NameMatcher:
    compare = staticmethod(compare)
    tokens = staticmethod(tokens)

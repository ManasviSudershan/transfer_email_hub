"""Port of Equivalency/SyllabusMatcher.cs: which outstanding course does a file (or a link) belong to? Pure code, no AI."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from transfer_agent.domain.equivalency.bu_syllabus_info import file_name_without_extension
from transfer_agent.domain.equivalency.equivalency_lookup import normalise


@dataclass(frozen=True, slots=True)
class SyllabusCandidate:
    request_id: int
    course_id: int
    code: str | None


class AttachKind(Enum):
    ByFileName = 0
    ByContent = 1
    NONE = 2
    Ambiguous = 3


@dataclass(frozen=True, slots=True)
class AttachDecision:
    kind: AttachKind
    candidate: SyllabusCandidate | None
    reason: str

    @property
    def attached(self) -> bool:
        return self.candidate is not None


@dataclass(frozen=True, slots=True)
class LinkRef:
    url: str
    line: str


HEADER_CHARS = 1500

_URL = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
_CODE_LIKE = re.compile(r"\b[A-Za-z]{2,6}[\s\-_]?\d{2,4}[A-Za-z]?\b")


def _hits(text: str | None, open_: list[SyllabusCandidate]) -> list[SyllabusCandidate]:
    """Candidates whose code appears as whole words in the text ("CS 12" is not found in "CS 120")."""
    haystack = " " + normalise(text) + " "
    found = []
    for c in open_:
        code = normalise(c.code)
        if len(code) > 0 and f" {code} " in haystack:
            found.append(c)
    return found


def match(file_name: str, text: str | None, open: list[SyllabusCandidate]) -> AttachDecision:
    by_name = _hits(file_name_without_extension(file_name), open)
    if len(by_name) == 1:
        return AttachDecision(AttachKind.ByFileName, by_name[0], "the file name carries the course code")
    if len(by_name) > 1:
        return AttachDecision(AttachKind.Ambiguous, None, "the file name fits more than one course")

    if text is not None and text.strip() != "":
        head = text[:HEADER_CHARS] if len(text) > HEADER_CHARS else text
        by_text = _hits(head, open)
        if len(by_text) == 1:
            return AttachDecision(AttachKind.ByContent, by_text[0], "the top of the document names the course")
        if len(by_text) > 1:
            return AttachDecision(AttachKind.Ambiguous, None, "the top of the document names more than one course")
    return AttachDecision(AttachKind.NONE, None, "no course code in the file name or at the top of the document")


def links(body: str | None) -> list[LinkRef]:
    """Web links the student wrote (quoted text of earlier mails is ignored), each with its line and the line before it."""
    result: list[LinkRef] = []
    if body is None or body.strip() == "":
        return result
    lines = body.replace("\r", "").split("\n")
    for i, line in enumerate(lines):
        if line.lstrip().startswith(">"):
            continue
        for m in _URL.finditer(line):
            url = m.group(0).rstrip(".,;)]>\"'")
            if len(url) < 10 or len(url) > 500:
                continue
            before = lines[i - 1] if i > 0 and not lines[i - 1].lstrip().startswith(">") else ""
            result.append(LinkRef(url, before + " " + line.replace(m.group(0), " ")))
    return result


def has_course_link(body: str | None) -> bool:
    return any(_CODE_LIKE.search(l.line) for l in links(body))


def match_link(link: LinkRef, open: list[SyllabusCandidate]) -> AttachDecision:
    hits = _hits(link.line, open)
    if len(hits) == 1:
        return AttachDecision(AttachKind.ByFileName, hits[0], "the link stands next to the course code")
    if len(hits) > 1:
        return AttachDecision(AttachKind.Ambiguous, None, "the link stands next to more than one course code")
    return AttachDecision(AttachKind.NONE, None, "no course code next to the link")


class SyllabusMatcher:
    LinkRef = LinkRef
    match = staticmethod(match)
    links = staticmethod(links)
    has_course_link = staticmethod(has_course_link)
    match_link = staticmethod(match_link)

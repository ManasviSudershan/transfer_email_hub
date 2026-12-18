"""Port of Matching/SyllabusSections.cs: the part of a syllabus that says what the course IS (description, outcomes, weekly topics)."""
from __future__ import annotations

import re

DIGEST_CHARS = 3600

_WANTED = ["DESCRIPTION", "OUTCOMES", "WEEKLY SCHEDULE", "SCHEDULE", "TOPICS", "LABORATORY"]
_HEADING = re.compile(r"^\d{1,2}\.\s+([A-Z][A-Z &/,\-]{3,})$")
_WHITESPACE = re.compile(r"\s+")


def _upper_invariant(s: str) -> str:
    out = []
    for c in s:
        u = c.upper()
        out.append(u if len(u) == 1 else c)
    return "".join(out)


def split(text: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    heading: str | None = None
    body: list[str] = []

    def flush() -> None:
        if heading is not None and heading not in sections:
            sections[heading] = "".join(body).strip()
        body.clear()

    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        if line.startswith("--- page "):
            continue
        m = _HEADING.search(line)
        if m:
            flush()
            heading = _upper_invariant(m.group(1).strip())
            continue
        if heading is not None:
            body.append(line + "\n")
    flush()
    return sections


def digest(text: str, title: str | None = None, max_chars: int = DIGEST_CHARS) -> str:
    """Title line + the wanted sections, cut to a size a model can compare five of at once."""
    sections = split(text)
    picked = [(k, v) for k, v in sections.items() if any(w in k for w in _WANTED) and "HUB" not in k]
    sb: list[str] = []
    if title is not None and title.strip() != "":
        sb.append(title + "\n")
    if len(picked) == 0:
        sb.append(text[:max_chars] if len(text) > max_chars else text)
    else:
        per = max(500, max_chars // len(picked))
        for name, body in picked:
            sb.append(f"[{name}]\n")
            clean = _WHITESPACE.sub(" ", body).strip()
            sb.append((clean[:per] if len(clean) > per else clean) + "\n")
    result = "".join(sb).strip()
    return result[:max_chars + 200] if len(result) > max_chars + 200 else result


class SyllabusSections:
    DIGEST_CHARS = DIGEST_CHARS
    split = staticmethod(split)
    digest = staticmethod(digest)

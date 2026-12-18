"""Test helpers: pull the seeded email templates out of schema.sql and build models that exercise them."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from transfer_agent.mail import template_renderer as tr

SCHEMA = Path(__file__).resolve().parents[2] / "transfer_agent" / "data" / "schema" / "schema.sql"


@dataclass(frozen=True)
class SeedTemplate:
    key: str
    description: str
    subject: str
    text: str
    html: str | None


def _read_literals(src: str, pos: int, count: int) -> tuple[list[str | None], int]:
    out: list[str | None] = []
    for _ in range(count):
        m = re.compile(r"\s*,?\s*(N?'|NULL)").match(src, pos)
        assert m, f"literal expected at {src[pos:pos + 40]!r}"
        if m.group(1) == "NULL":
            out.append(None)
            pos = m.end()
            continue
        i = m.end()
        buf = []
        while True:
            j = src.index("'", i)
            buf.append(src[i:j])
            if src.startswith("''", j):
                buf.append("'")
                i = j + 2
            else:
                pos = j + 1
                break
        out.append("".join(buf))
    return out, pos


def load_seed_templates(schema_text: str | None = None) -> list[SeedTemplate]:
    text = schema_text if schema_text is not None else SCHEMA.read_text(encoding="utf-8")
    result = []
    for m in re.finditer(r"INSERT INTO email_templates \([^)]*\)\s+VALUES\s+\(", text):
        lits, _ = _read_literals(text, m.end(), 5)
        result.append(SeedTemplate(lits[0], lits[1], lits[2], lits[3], lits[4]))  # type: ignore[arg-type]
    return result


# --------------------------------------------------------------------------------------------------------------------------------
# model builder: walks the template ASTs and invents values for every variable the template reads
# --------------------------------------------------------------------------------------------------------------------------------
class _Node:
    def __init__(self) -> None:
        self.children: dict[str, _Node] = {}
        self.iterated = False
        self.number = False
        self.strings: list[str] = []


def _path(expr, env: dict[str, tuple]) -> tuple | None:
    kind = expr[0]
    if kind == "var":
        if expr[1] == "for":
            return None
        return env.get(expr[1], (expr[1],))
    if kind == "member":
        base = _path(expr[1], env)
        return None if base is None else base + (expr[2],)
    if kind == "index":
        base = _path(expr[1], env)
        return None if base is None else base + ("[]",)
    return None


def build_models(templates: list[str | None]) -> list[dict[str, Any]]:
    root = _Node()
    assigned: set[str] = set()

    def node_at(path: tuple) -> _Node:
        n = root
        for p in path:
            n = n.children.setdefault(p, _Node())
        return n

    def walk_expr(expr, env):
        kind = expr[0]
        if kind in ("var", "member", "index"):
            p = _path(expr, env)
            if p is not None and p[0] not in assigned:
                node_at(p)
            if kind == "index":
                walk_expr(expr[2], env)
            if kind in ("member", "index"):
                walk_expr(expr[1], env)
        elif kind == "bin":
            a, b = expr[2], expr[3]
            for left, right in ((a, b), (b, a)):
                lp = _path(left, env)
                if lp is not None and right[0] == "lit" and lp[0] not in assigned:
                    n = node_at(lp)
                    if isinstance(right[1], (int,)) and not isinstance(right[1], bool):
                        n.number = True
                    elif isinstance(right[1], str):
                        n.strings.append(right[1])
            walk_expr(a, env)
            walk_expr(b, env)
        elif kind == "un":
            walk_expr(expr[2], env)
        elif kind == "pipe":
            walk_expr(expr[1], env)

    def walk(nodes, env):
        for n in nodes:
            if isinstance(n, tr._If):
                for cond, body in n.branches:
                    if cond is not None:
                        walk_expr(cond, env)
                    walk(body, env)
            elif isinstance(n, tr._For):
                walk_expr(n.source, env)
                sp = _path(n.source, env)
                if sp is not None:
                    node_at(sp).iterated = True
                    env2 = dict(env)
                    env2[n.var] = sp + ("[]",)
                    walk(n.body, env2)
                    walk(n.else_body, env)
                else:
                    walk(n.body, env)
            elif n[0] == "print":
                walk_expr(n[1], env)
            elif n[0] == "assign":
                assigned.add(n[1])
                walk_expr(n[2], env)

    parsed = [tr._parse_template(t) for t in templates if t is not None]
    for p in parsed:
        for n in _flatten_assigns(p):
            assigned.add(n)
    for p in parsed:
        walk(p, {})

    def is_list(n: _Node) -> bool:
        return n.iterated or "[]" in n.children or (set(n.children) == {"size"})

    def make(n: _Node, name: str, variant: int):
        if is_list(n):
            count = [2, 0, 1][variant]
            item = n.children.get("[]", _Node())
            return [make(item, name, variant) for _ in range(count)]
        kids = {k: v for k, v in n.children.items() if k != "[]"}
        if kids:
            return {k: make(v, k, variant) for k, v in kids.items()}
        if n.number:
            return [60, 0, 40][variant]
        if n.strings:
            return n.strings[variant % len(n.strings)] if variant != 1 else (n.strings[1] if len(n.strings) > 1 else "zzz")
        return ["Val & 'q' <b> é", "", None][variant]

    models = []
    for variant in range(3):
        models.append({k: make(v, k, variant) for k, v in root.children.items() if k not in assigned})
    return models


def _flatten_assigns(nodes) -> set[str]:
    found: set[str] = set()
    for n in nodes:
        if isinstance(n, tr._If):
            for _, body in n.branches:
                found |= _flatten_assigns(body)
        elif isinstance(n, tr._For):
            found |= _flatten_assigns(n.body) | _flatten_assigns(n.else_body)
        elif n[0] == "assign":
            found.add(n[1])
    return found

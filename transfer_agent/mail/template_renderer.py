"""Port of TemplateRenderer.cs.

The C# code renders the email_templates rows with Scriban (StrictVariables, no relaxed member access). Python has no Scriban, so this
module implements the subset of the Scriban language the templates use, with the semantics verified against Scriban 7.5.3:

* ``{{ expr }}`` prints a value (null prints nothing, true/false print ``true``/``false``, a decimal keeps its scale);
* ``{{ name = expr }}`` assigns a global (assignments persist across the subject, text and html renders of one call);
* ``{{ if }} / {{ else if }} / {{ else }} / {{ end }}``, ``{{ for x in list }} ... {{ else }} ... {{ end }}`` with ``for.first``,
  ``for.last``, ``for.index``, ``for.rindex``, ``for.length``, ``for.even``, ``for.odd``;
* ``{{-`` and ``-}}`` strip all whitespace before / after the tag;
* expressions: literals, variables, ``a.b``, ``a[i]``, ``.size``, ``== != < > <= >=``, ``&& || !`` (short-circuit, boolean result),
  ``+ - * / %``, parentheses, and the pipe ``| html.escape``;
* truthiness: only null and false are false (an empty string, 0 and an empty list are TRUE, as in Scriban);
* strict variables: an unknown variable or member raises :class:`EmailTemplateError`.

Values are inserted as data and never re-parsed as template code, so a hostile file name cannot inject anything.
"""
from __future__ import annotations

import dataclasses
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any, Mapping

from transfer_agent.mail import email_layout
from transfer_agent.mail.email_layout import html_encode


class EmailTemplateError(RuntimeError):
    """A template that does not parse, or fails while rendering (unknown variable, bad member, ...)."""


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    subject: str
    text: str
    html: str | None


# ------------------------------------------------------------------------------------------------------------------------------
# expression lexer / parser
# ------------------------------------------------------------------------------------------------------------------------------
_TOKEN = re.compile(
    r"""\s*(?:
      (?P<num>\d+(?:\.\d+)?)
     |(?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
     |(?P<id>[A-Za-z_][A-Za-z0-9_]*)
     |(?P<op>\|\||&&|==|!=|<=|>=|[<>+\-*/%!()\[\].|])
    )""",
    re.VERBOSE,
)

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'", "0": "\0", "b": "\b", "f": "\f", "v": "\v"}


def _unescape(raw: str) -> str:
    body = raw[1:-1]
    out, i = [], 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", body[i + 2 : i + 6]):
                out.append(chr(int(body[i + 2 : i + 6], 16)))
                i += 6
                continue
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _tokenize(src: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while True:
        if src[pos:].strip() == "":
            return tokens
        m = _TOKEN.match(src, pos)
        if not m or m.end() == pos:
            raise EmailTemplateError(f"unexpected character '{src[pos:].lstrip()[:1]}' in expression: {src.strip()}")
        pos = m.end()
        kind = m.lastgroup or ""
        tokens.append((kind, m.group(kind)))


class _Parser:
    """Recursive descent. AST nodes are tuples: ('lit', v) ('var', name) ('member', e, name) ('index', e, e) ('bin', op, a, b)
    ('un', op, e) ('pipe', e, func_name)."""

    def __init__(self, src: str) -> None:
        self.src = src
        self.toks = _tokenize(src)
        self.i = 0

    def _peek(self) -> tuple[str, str] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def _take(self) -> tuple[str, str]:
        t = self._peek()
        if t is None:
            raise EmailTemplateError(f"unexpected end of expression: {self.src.strip()}")
        self.i += 1
        return t

    def _is_op(self, *ops: str) -> bool:
        t = self._peek()
        return t is not None and t[0] == "op" and t[1] in ops

    def parse(self) -> Any:
        node = self._pipe()
        if self._peek() is not None:
            raise EmailTemplateError(f"unexpected '{self._peek()[1]}' in expression: {self.src.strip()}")  # type: ignore[index]
        return node

    def _pipe(self) -> Any:
        node = self._or()
        while self._is_op("|"):
            self._take()
            kind, name = self._take()
            if kind != "id":
                raise EmailTemplateError(f"function name expected after '|' in: {self.src.strip()}")
            while self._is_op("."):
                self._take()
                k2, n2 = self._take()
                if k2 != "id":
                    raise EmailTemplateError(f"function name expected after '|' in: {self.src.strip()}")
                name += "." + n2
            node = ("pipe", node, name)
        return node

    def _or(self) -> Any:
        node = self._and()
        while self._is_op("||"):
            self._take()
            node = ("bin", "||", node, self._and())
        return node

    def _and(self) -> Any:
        node = self._eq()
        while self._is_op("&&"):
            self._take()
            node = ("bin", "&&", node, self._eq())
        return node

    def _eq(self) -> Any:
        node = self._cmp()
        while self._is_op("==", "!="):
            op = self._take()[1]
            node = ("bin", op, node, self._cmp())
        return node

    def _cmp(self) -> Any:
        node = self._add()
        while self._is_op("<", ">", "<=", ">="):
            op = self._take()[1]
            node = ("bin", op, node, self._add())
        return node

    def _add(self) -> Any:
        node = self._mul()
        while self._is_op("+", "-"):
            op = self._take()[1]
            node = ("bin", op, node, self._mul())
        return node

    def _mul(self) -> Any:
        node = self._unary()
        while self._is_op("*", "/", "%"):
            op = self._take()[1]
            node = ("bin", op, node, self._unary())
        return node

    def _unary(self) -> Any:
        if self._is_op("!", "-"):
            op = self._take()[1]
            return ("un", op, self._unary())
        return self._postfix()

    def _postfix(self) -> Any:
        node = self._primary()
        while True:
            if self._is_op("."):
                self._take()
                kind, name = self._take()
                if kind != "id":
                    raise EmailTemplateError(f"member name expected after '.' in: {self.src.strip()}")
                node = ("member", node, name)
            elif self._is_op("["):
                self._take()
                idx = self._pipe()
                if not self._is_op("]"):
                    raise EmailTemplateError(f"']' expected in: {self.src.strip()}")
                self._take()
                node = ("index", node, idx)
            else:
                return node

    def _primary(self) -> Any:
        kind, text = self._take()
        if kind == "num":
            return ("lit", Decimal(text) if "." in text else int(text))
        if kind == "str":
            return ("lit", _unescape(text))
        if kind == "id":
            if text == "true":
                return ("lit", True)
            if text == "false":
                return ("lit", False)
            if text in ("null", "nil"):
                return ("lit", None)
            return ("var", text)
        if text == "(":
            node = self._pipe()
            if not self._is_op(")"):
                raise EmailTemplateError(f"')' expected in: {self.src.strip()}")
            self._take()
            return node
        raise EmailTemplateError(f"unexpected '{text}' in expression: {self.src.strip()}")


def _parse_expr(src: str) -> Any:
    if src.strip() == "":
        raise EmailTemplateError("empty expression")
    return _Parser(src).parse()


# ------------------------------------------------------------------------------------------------------------------------------
# template parser (tags + blocks)
# ------------------------------------------------------------------------------------------------------------------------------
@dataclass(slots=True)
class _If:
    branches: list[tuple[Any, list]]  # (condition, body); the else branch has condition None


@dataclass(slots=True)
class _For:
    var: str
    source: Any
    body: list
    else_body: list


_ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.*)$", re.DOTALL)
_FOR = re.compile(r"^for\s+([A-Za-z_][A-Za-z0-9_]*)\s+in\s+(.*)$", re.DOTALL)
_WS = " \t\r\n"


def _split_tags(text: str) -> list[tuple[str, str]]:
    """-> [('text', s) | ('tag', code)] with the ``{{-`` / ``-}}`` whitespace control already applied."""
    parts: list[tuple[str, str]] = []
    pos, n = 0, len(text)
    strip_next = False
    while True:
        start = text.find("{{", pos)
        if start < 0:
            chunk = text[pos:]
            if strip_next:
                chunk = chunk.lstrip()
            if chunk:
                parts.append(("text", chunk))
            return parts
        chunk = text[pos:start]
        if strip_next:
            chunk = chunk.lstrip()
        code_start = start + 2
        trim_before = code_start < n and text[code_start] == "-"
        if trim_before:
            code_start += 1
            chunk = chunk.rstrip()
        if chunk:
            parts.append(("text", chunk))
        # find the closing }} outside string literals
        j, quote = code_start, ""
        while j < n:
            c = text[j]
            if quote:
                if c == "\\":
                    j += 2
                    continue
                if c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
            elif c == "}" and text.startswith("}}", j):
                break
            j += 1
        else:
            raise EmailTemplateError("<input> : error : Unexpected end of template: '}}' not found")
        code = text[code_start:j]
        strip_next = False
        if code.endswith("-") and (len(code) == 1 or code[-2] in _WS):
            code = code[:-1]
            strip_next = True
        parts.append(("tag", code.strip()))
        pos = j + 2


@lru_cache(maxsize=512)
def _parse_template(text: str) -> tuple:
    root: list = []
    # stack entries: (kind, node, current_body); kind in 'if' / 'for'
    stack: list[tuple[str, Any, list]] = []
    body = root

    for kind, value in _split_tags(text):
        if kind == "text":
            body.append(("text", value))
            continue
        code = value
        word = code.split(None, 1)[0] if code else ""
        if word == "if" and (len(code) == 2 or code[2] in _WS or code[2] == "("):
            node = _If([(_parse_expr(code[2:]), [])])
            body.append(node)
            stack.append(("if", node, node.branches[0][1]))
            body = node.branches[0][1]
        elif word == "else":
            if not stack:
                raise EmailTemplateError("<input> : error : Found <else> statement without a corresponding beginning of a block")
            rest = code[4:].strip()
            skind, node, _ = stack[-1]
            if skind == "if":
                if rest.startswith("if") and (len(rest) == 2 or rest[2] in _WS or rest[2] == "("):
                    branch: tuple[Any, list] = (_parse_expr(rest[2:]), [])
                elif rest == "":
                    branch = (None, [])
                else:
                    raise EmailTemplateError(f"<input> : error : Unexpected token after else: {rest}")
                node.branches.append(branch)
                body = branch[1]
                stack[-1] = (skind, node, body)
            else:
                if rest != "":
                    raise EmailTemplateError(f"<input> : error : Unexpected token after else in for: {rest}")
                body = node.else_body
                stack[-1] = (skind, node, body)
        elif word == "end" and code == "end":
            if not stack:
                raise EmailTemplateError("<input> : error : Found <end> statement without a corresponding beginning of a block")
            stack.pop()
            body = stack[-1][2] if stack else root
        elif word == "for":
            m = _FOR.match(code)
            if not m:
                raise EmailTemplateError(f"<input> : error : Invalid for statement: {code}")
            fnode = _For(m.group(1), _parse_expr(m.group(2)), [], [])
            body.append(fnode)
            stack.append(("for", fnode, fnode.body))
            body = fnode.body
        else:
            m = _ASSIGN.match(code)
            if m:
                body.append(("assign", m.group(1), _parse_expr(m.group(2))))
            else:
                body.append(("print", _parse_expr(code)))
    if stack:
        raise EmailTemplateError("<input> : error : Unexpected end of template: a block is missing its <end>")
    return tuple(root)


# ------------------------------------------------------------------------------------------------------------------------------
# evaluation
# ------------------------------------------------------------------------------------------------------------------------------
def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def _to_decimal(v: Any) -> Decimal:
    if isinstance(v, float):
        return Decimal(repr(v))
    return Decimal(v)


def to_text(v: Any) -> str:
    """How Scriban prints a value."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return v
    if isinstance(v, int):
        return str(v)
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, float):
        if math.isfinite(v) and v == int(v) and abs(v) < 1e15:
            return str(int(v))
        return repr(v)
    if isinstance(v, datetime):
        return v.strftime("%d %b %Y")
    if isinstance(v, date):
        return v.strftime("%d %b %Y")
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_quoted(x) for x in v) + "]"
    if isinstance(v, Mapping):
        return "{" + ", ".join(f"{k}: {_quoted(x)}" for k, x in v.items()) + "}"
    return str(v)


def _quoted(v: Any) -> str:
    return '"' + v + '"' if isinstance(v, str) else to_text(v)


def truthy(v: Any) -> bool:
    return not (v is None or v is False)


def _equal(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) and isinstance(b, bool):
        return a == b
    if _is_number(a) and _is_number(b):
        return _to_decimal(a) == _to_decimal(b)
    if isinstance(a, str) or isinstance(b, str):
        return to_text(a) == to_text(b)
    return a == b


def _compare(a: Any, b: Any) -> int | None:
    if a is None or b is None:
        return None
    if _is_number(a) and _is_number(b):
        x, y = _to_decimal(a), _to_decimal(b)
    elif isinstance(a, str) and isinstance(b, str):
        x, y = a, b  # type: ignore[assignment]
    else:
        # a number against a string: compare the number with the text read as a number, else compare the texts
        try:
            x, y = _to_decimal(a) if _is_number(a) else Decimal(str(a)), _to_decimal(b) if _is_number(b) else Decimal(str(b))
        except Exception:
            x, y = to_text(a), to_text(b)  # type: ignore[assignment]
    return (x > y) - (x < y)  # type: ignore[operator]


def _arith(op: str, a: Any, b: Any) -> Any:
    if op == "+" and (isinstance(a, str) or isinstance(b, str)):
        return to_text(a) + to_text(b)
    if op == "*" and isinstance(a, str) and isinstance(b, int) and not isinstance(b, bool):
        return a * b
    if not (_is_number(a) and _is_number(b)):
        raise EmailTemplateError(f"Operator '{op}' is not supported between '{to_text(a)}' and '{to_text(b)}'")
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        x, y = _to_decimal(a), _to_decimal(b)
    elif isinstance(a, float) or isinstance(b, float):
        x, y = float(a), float(b)  # type: ignore[assignment]
    else:
        x, y = a, b
    try:
        if op == "+":
            return x + y
        if op == "-":
            return x - y
        if op == "*":
            return x * y
        if op == "/":
            if isinstance(x, int) and isinstance(y, int):
                return float(x) / float(y)
            return x / y
        if op == "%":
            if isinstance(x, int) and isinstance(y, int):
                return int(math.fmod(x, y))
            return math.fmod(x, y) if isinstance(x, float) else x % y  # the sign follows the dividend, like C#
    except ZeroDivisionError as ex:
        raise EmailTemplateError("Division by zero") from ex
    raise EmailTemplateError(f"Unknown operator {op}")  # pragma: no cover


_FUNCTIONS = {
    "html.escape": lambda v: html_encode(to_text(v)),
}


class _Context:
    def __init__(self, model: Mapping[str, Any]) -> None:
        self.globals: dict[str, Any] = dict(model)
        self.locals: list[dict[str, Any]] = []

    # --- variables
    def lookup(self, name: str) -> Any:
        for scope in reversed(self.locals):
            if name in scope:
                return scope[name]
        if name in self.globals:
            return self.globals[name]
        raise EmailTemplateError(f"The variable or function `{name}` was not found")

    def member(self, base: Any, name: str) -> Any:
        if base is None:
            raise EmailTemplateError(f"Object is null. Cannot access member: {name}")
        if isinstance(base, Mapping):
            if name in base:
                return base[name]
            if name == "size":
                return len(base)
            raise EmailTemplateError(f"Cannot get member with name {name}.")
        if name == "size" and isinstance(base, (list, tuple, str, set, frozenset)):
            return len(base)
        if dataclasses.is_dataclass(base) and not isinstance(base, type) and hasattr(base, name):
            return getattr(base, name)
        raise EmailTemplateError(f"Cannot get member with name {name}.")

    def index(self, base: Any, idx: Any) -> Any:
        if base is None:
            raise EmailTemplateError("Object is null. Cannot access an index")
        if isinstance(base, (list, tuple)):
            if not _is_number(idx):
                raise EmailTemplateError("Array index must be a number")
            k = int(idx)
            if k < 0:
                k += len(base)
            return base[k] if 0 <= k < len(base) else None
        if isinstance(base, Mapping):
            return base.get(to_text(idx))
        if isinstance(base, str):
            k = int(idx)
            return base[k] if 0 <= k < len(base) else None
        raise EmailTemplateError("Cannot access an index on this value")

    # --- expressions
    def eval(self, node: Any) -> Any:
        kind = node[0]
        if kind == "lit":
            return node[1]
        if kind == "var":
            return self.lookup(node[1])
        if kind == "member":
            return self.member(self.eval(node[1]), node[2])
        if kind == "index":
            return self.index(self.eval(node[1]), self.eval(node[2]))
        if kind == "un":
            v = self.eval(node[2])
            if node[1] == "!":
                return not truthy(v)
            if not _is_number(v):
                raise EmailTemplateError("Operator '-' needs a number")
            return -v
        if kind == "pipe":
            fn = _FUNCTIONS.get(node[2])
            if fn is None:
                raise EmailTemplateError(f"The function `{node[2]}` was not found")
            return fn(self.eval(node[1]))
        # binary
        op = node[1]
        if op == "&&":
            return truthy(self.eval(node[2])) and truthy(self.eval(node[3]))
        if op == "||":
            return truthy(self.eval(node[2])) or truthy(self.eval(node[3]))
        a, b = self.eval(node[2]), self.eval(node[3])
        if op == "==":
            return _equal(a, b)
        if op == "!=":
            return not _equal(a, b)
        if op in ("<", ">", "<=", ">="):
            c = _compare(a, b)
            if c is None:
                return False
            return {"<": c < 0, ">": c > 0, "<=": c <= 0, ">=": c >= 0}[op]
        return _arith(op, a, b)

    # --- statements
    def run(self, nodes, out: list[str]) -> None:
        for node in nodes:
            if isinstance(node, _If):
                for cond, body in node.branches:
                    if cond is None or truthy(self.eval(cond)):
                        self.run(body, out)
                        break
            elif isinstance(node, _For):
                self._run_for(node, out)
            else:
                kind = node[0]
                if kind == "text":
                    out.append(node[1])
                elif kind == "print":
                    out.append(to_text(self.eval(node[1])))
                else:  # assign
                    self.globals[node[1]] = self.eval(node[2])

    def _run_for(self, node: _For, out: list[str]) -> None:
        source = self.eval(node.source)
        if source is None:
            return
        if isinstance(source, (str, bytes, Mapping)) or not hasattr(source, "__iter__"):
            raise EmailTemplateError(f"Unexpected type `{type(source).__name__}` for iterator")
        items = list(source)
        if not items:
            self.run(node.else_body, out)
            return
        n = len(items)
        for i, item in enumerate(items):
            loop = {"first": i == 0, "last": i == n - 1, "index": i, "rindex": n - 1 - i, "length": n, "even": i % 2 == 0, "odd": i % 2 == 1}
            self.locals.append({node.var: item, "for": loop})
            try:
                self.run(node.body, out)
            finally:
                self.locals.pop()


def _run(text: str, ctx: _Context) -> str:
    try:
        nodes = _parse_template(text)
    except EmailTemplateError as ex:
        raise EmailTemplateError("Email template error: " + str(ex)) from ex
    out: list[str] = []
    ctx.run(nodes, out)
    return "".join(out)


def _to_model(value: Any) -> Any:
    """Counterpart of TemplateRenderer.Convert: tuples/generators become lists, nested mappings are kept as they are."""
    if isinstance(value, Mapping):
        return {k: _to_model(v) for k, v in value.items()}
    if isinstance(value, (str, bytes)) or value is None:
        return value
    if isinstance(value, (list, tuple, set, frozenset)) or (hasattr(value, "__iter__") and not dataclasses.is_dataclass(value)):
        return [_to_model(v) for v in value]
    return value


def render(subject_template: str, text_template: str, html_template: str | None, model: Mapping[str, Any]) -> RenderedEmail:
    """Renders an email template (subject, text, optional html) from plain values."""
    ctx = _Context({k: _to_model(v) for k, v in model.items()})

    # A subject is one line, whatever the template or the values contain.
    subject = " ".join(p for p in re.split(r"[\r\n]", _run(subject_template, ctx)) if p).strip()
    text = _run(text_template, ctx).strip()
    # the template holds the content; the shared layout (header, card, footer) goes around it
    html = None if html_template is None else email_layout.wrap(_run(html_template, ctx).strip(), subject)
    return RenderedEmail(subject, text, html)


class TemplateRenderer:
    """Static-class style access (``TemplateRenderer.render(...)``)."""

    render = staticmethod(render)

"""Helpers shared by the tool modules: the PASS/FAIL reporter, repository root lookup, and late binding to the worker services (which are ported in
other modules, so they are looked up when a tool runs, not when it is imported)."""
from __future__ import annotations

import importlib
import pkgutil
import re
import uuid
from pathlib import Path
from typing import Any, Callable

MARKERS = ("pyproject.toml",)


def find_repo_root(*starts: str | Path) -> Path | None:
    """The folder holding pyproject.toml, searched upwards from the given folders, this file and the current directory."""
    candidates = [Path(s) for s in starts] + [Path(__file__).resolve(), Path.cwd()]
    for start in candidates:
        for d in [start, *start.parents]:
            if any((d / m).exists() for m in MARKERS):
                return d
    return None


def require_repo_root() -> Path | None:
    root = find_repo_root()
    if root is None:
        print("Run this from inside the repository (pyproject.toml not found).")
    return root


def short_tag() -> str:
    return uuid.uuid4().hex[:8]


class Checker:
    """check(ok, what, detail) prints 'PASS  what  [detail]' or 'FAIL ...' and counts the failures, like the Check local function of the C# tools."""

    def __init__(self) -> None:
        self.failures = 0
        self.passes = 0

    def check(self, ok: bool, what: str, detail: Any = None) -> bool:
        print(f"{'PASS' if ok else 'FAIL'}  {what}{'' if detail is None else f'  [{detail}]'}")
        if ok:
            self.passes += 1
        else:
            self.failures += 1
        return bool(ok)

    __call__ = check

    @property
    def ok(self) -> bool:
        return self.failures == 0


def norm_name(value: Any) -> str:
    return re.sub(r"[\s_]+", "", str(getattr(value, "name", value))).lower()


def enum_is(value: Any, name: str) -> bool:
    """True if the enum member (or string) is the given name, ignoring case and underscores (ProcessStatus.Processed == "processed" == "PROCESSED")."""
    return norm_name(value) == norm_name(name)


def exit_code(ok: bool) -> int:
    return 0 if ok else 1


def attr(container: Any, *names: str) -> Any:
    """The first attribute of the container that exists (the container's attribute is the snake_case of the C# class name)."""
    for n in names:
        if hasattr(container, n):
            return getattr(container, n)
    raise AttributeError(f"the container has none of: {', '.join(names)}")


_WORKER_MODULES: list[str] | None = None


def _worker_modules() -> list[str]:
    global _WORKER_MODULES
    if _WORKER_MODULES is None:
        import transfer_agent.cli as pkg
        _WORKER_MODULES = [m.name for m in pkgutil.walk_packages(pkg.__path__, "transfer_agent.cli.") if ".tools" not in m.name]
    return _WORKER_MODULES


def load(class_name: str, *module_hints: str) -> Any:
    """Finds a class (or function) of the worker layer: first in the hinted modules, then anywhere under transfer_agent.cli."""
    for hint in module_hints:
        try:
            mod = importlib.import_module(hint)
        except ImportError:
            continue
        if hasattr(mod, class_name):
            return getattr(mod, class_name)
    for name in _worker_modules():
        try:
            mod = importlib.import_module(name)
        except Exception:  # a module that does not import yet must not hide the others
            continue
        if hasattr(mod, class_name):
            return getattr(mod, class_name)
    raise ImportError(f"{class_name} was not found in transfer_agent.cli ({', '.join(module_hints)})")


def decision_options(hmac_key: str) -> Any:
    """DecisionOptions(hmac_key=...) (a dataclass with a key() method that returns the key bytes)."""
    cls = load("DecisionOptions", "transfer_agent.infrastructure.mail_options_extra", "transfer_agent.bootstrap.config")
    return cls(hmac_key=hmac_key)


def hmac_key_bytes(options: Any) -> bytes:
    key = getattr(options, "key", None)
    if callable(key):
        return key()
    return str(options.hmac_key).encode("utf-8")


def local_file_store(root: str) -> Any:
    """A LocalFileStore on a plain absolute folder (the C# class has a constructor for that)."""
    cls = load("LocalFileStore", "transfer_agent.infrastructure.local_file_store")
    try:
        return cls(root)
    except TypeError:
        storage = load("StorageOptions", "transfer_agent.infrastructure.local_file_store")
        return cls(storage(root=root))


def guarded_sender(gateway: Any, factory: Any, mail_user: str) -> Any:
    from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
    from transfer_agent.mail.mail_options import MailOptions
    cls = load("GuardedMailSender", "transfer_agent.infrastructure.guarded_mail_sender")
    return cls(gateway, OutboundLogRepository(factory), MailOptions(user=mail_user))


def apply_schema(container: Any) -> Any:
    migrator = attr(container, "schema_migrator")
    migrator.apply()
    return migrator


def run_checked(fn: Callable[[], bool]) -> int:
    return exit_code(fn())


# ---- formatting helpers (the C# composite formats the tools print with) ----
from decimal import ROUND_HALF_UP, Decimal  # noqa: E402


def ljust(value: Any, width: int) -> str:
    """{value,-width}"""
    return ("" if value is None else str(value)).ljust(width)


def rjust(value: Any, width: int) -> str:
    """{value,width}"""
    return ("" if value is None else str(value)).rjust(width)


def fixed(value: Any, decimals: int) -> str:
    """{value:0.00} (decimals=2), rounding half away from zero like .NET."""
    d = Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return f"{d:.{decimals}f}"


def up_to_two(value: Any) -> str:
    """{value:0.##}: at most two decimals, no trailing zeros."""
    if value is None:
        return ""
    d = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = f"{d:.2f}".rstrip("0").rstrip(".")
    return s or "0"


def percent0(value: Any) -> str:
    """{value:P0}"""
    d = (Decimal(str(value)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return f"{d}%"


def decimal_of(value: Any) -> Decimal:
    return Decimal(str(value))


def norm_words(s: Any) -> str:
    """Lower-cased, whitespace collapsed (the N() helper of the evaluation tools)."""
    return " ".join(("" if s is None else str(s)).split()).lower()

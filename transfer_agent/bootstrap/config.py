"""Layered configuration (replaces IConfiguration / user-secrets / Key Vault).

Layers, later ones win (keys are case-insensitive, ``:`` separates sections):
  1. ``transfer_agent/bootstrap/appsettings.json``
  2. ``config.local.json`` at the repository root (git-ignored; secrets: Mail:AppPassword, Anthropic:ApiKey, Decision:HmacKey ...)
  3. environment variables (``Database__ConnectionString`` -> ``Database:ConnectionString``; a variable without ``__`` is a top-level key, e.g. PORT)
  4. command-line overrides ``--Key:Sub=value`` (a ``--flag`` without ``=`` is a tool flag, not configuration)
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, TypeVar

T = TypeVar("T")

PACKAGE_DIR = Path(__file__).resolve().parents[1]          # transfer_agent/
CONFIG_DIR = Path(__file__).resolve().parent               # transfer_agent/bootstrap/
REPO_ROOT = PACKAGE_DIR.parent
APPSETTINGS = CONFIG_DIR / "appsettings.json"
LOCAL_CONFIG = REPO_ROOT / "config.local.json"

_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


def _find(d: Mapping[str, Any], key: str) -> str | None:
    low = key.lower()
    for k in d:
        if k.lower() == low:
            return k
    return None


def _flatten(prefix: str, value: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(value, Mapping):
        for k, v in value.items():
            yield from _flatten(f"{prefix}:{k}" if prefix else str(k), v)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _flatten(f"{prefix}:{i}", v)
    else:
        yield prefix, value


class Config:
    def __init__(self, data: Mapping[str, Any] | None = None, repo_root: Path | None = None) -> None:
        self._data: dict[str, Any] = {}
        self.repo_root = Path(repo_root) if repo_root else REPO_ROOT
        if data:
            self.merge(data)

    # ------------------------------------------------------------------ building
    def set(self, key: str, value: Any) -> None:
        parts = [p for p in key.replace("__", ":").split(":") if p != ""]
        if not parts:
            return
        node = self._data
        for p in parts[:-1]:
            k = _find(node, p)
            if k is None or not isinstance(node[k], dict):
                k = k or p
                node[k] = {}
            node = node[k]
        last = _find(node, parts[-1]) or parts[-1]
        node[last] = value

    def merge(self, data: Mapping[str, Any]) -> None:
        for key, value in _flatten("", data):
            if key:
                self.set(key, value)

    @classmethod
    def load(cls, args: Iterable[str] | None = None, env: Mapping[str, str] | None = None, *,
             appsettings: Path | None = None, local: Path | None = None, repo_root: Path | None = None) -> "Config":
        cfg = cls(repo_root=repo_root)
        for path in (appsettings or APPSETTINGS, local or LOCAL_CONFIG):
            if Path(path).is_file():
                cfg.merge(json.loads(Path(path).read_text(encoding="utf-8-sig")))
        for k, v in (os.environ if env is None else env).items():
            cfg.set(k, v)
        for a in args or []:
            m = re.match(r"^--([^=\s]+)=(.*)$", a, re.S)
            if m:
                cfg.set(m.group(1), m.group(2))
        return cfg

    # ------------------------------------------------------------------ reading
    def _lookup(self, key: str) -> Any:
        node: Any = self._data
        for p in [p for p in key.replace("__", ":").split(":") if p != ""]:
            if not isinstance(node, dict):
                return None
            k = _find(node, p)
            if k is None:
                return None
            node = node[k]
        return node

    def get(self, key: str, default: Any = None) -> Any:
        v = self._lookup(key)
        return default if v is None or isinstance(v, dict) else v

    def get_str(self, key: str, default: str = "") -> str:
        v = self.get(key)
        return default if v is None else str(v)

    def get_bool(self, key: str, default: bool = False) -> bool:
        v = self.get(key)
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return bool(v)
        if isinstance(v, str):
            s = v.strip().lower()
            if s in _TRUE:
                return True
            if s in _FALSE:
                return False
        return default

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(str(self.get(key, default)).strip())
        except ValueError:
            return default

    def section(self, name: str) -> dict[str, Any]:
        """The section as a plain nested dict (empty if absent). Safe to modify."""
        v = self._lookup(name)
        return json.loads(json.dumps(v)) if isinstance(v, dict) else {}

    def as_dict(self) -> dict[str, Any]:
        return json.loads(json.dumps(self._data))

    def options(self, cls: type[T], section: str) -> T:
        return options_from_section(cls, self.section(section))

    # ------------------------------------------------------------------ paths
    def resolve_path(self, value: str | os.PathLike[str]) -> Path:
        """Relative paths are tried against the repository root, then transfer_agent/, then transfer_agent/bootstrap/ (the first
        that exists wins; otherwise the repository-root form is returned, e.g. for a storage folder that is yet to be created)."""
        p = Path(value)
        if p.is_absolute():
            return p
        candidates = [self.repo_root / p, PACKAGE_DIR / p, CONFIG_DIR / p]
        for c in candidates:
            if c.exists():
                return Path(os.path.normpath(c))
        return Path(os.path.normpath(candidates[0]))


def _norm(name: str) -> str:
    return name.replace("_", "").lower()


def _coerce(value: Any, like: Any) -> Any:
    if value is None:
        return like
    if isinstance(like, bool):
        return value if isinstance(value, bool) else str(value).strip().lower() in _TRUE
    if isinstance(like, int):
        return int(str(value).strip())
    if isinstance(like, float):
        return float(str(value).strip())
    if like is None or isinstance(like, str):
        return value if isinstance(value, str) or like is None and not isinstance(value, (int, float, bool)) else str(value)
    try:
        return type(like)(str(value))      # Decimal and friends
    except Exception:
        return value


def options_from_section(cls: type[T], section: Mapping[str, Any]) -> T:
    """Fills an options dataclass from a config section (keys match field names ignoring case and underscores)."""
    by_norm = {_norm(k): v for k, v in section.items()}
    default = cls()  # type: ignore[call-arg]
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):  # type: ignore[arg-type]
        if _norm(f.name) in by_norm and by_norm[_norm(f.name)] is not None:
            kwargs[f.name] = _coerce(by_norm[_norm(f.name)], getattr(default, f.name))
    return dataclasses.replace(default, **kwargs)  # type: ignore[type-var]

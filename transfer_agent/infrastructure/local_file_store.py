"""Port of LocalFileStore.cs: where accepted attachments live. Local disk now (storage/cases/<case-id>/)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from transfer_agent.domain.files import safe_file_name


@dataclass(slots=True)
class StorageOptions:
    # Relative paths are resolved against the content root (the Worker folder), like Workbook:Path.
    root: str = "../../storage"


@runtime_checkable
class IFileStore(Protocol):
    def save(self, case_id: str, sha256: str, file_name: str, content: bytes) -> str:
        """Returns the path relative to the storage root, e.g. cases/BU-TC-2026-0001/ab12cd34ef56_transcript.pdf"""
        ...

    def read(self, relative_path: str) -> bytes:
        """The bytes of a file saved earlier, by the relative path save() returned."""
        ...


def _inside(root: str, full: str) -> bool:
    return os.path.normcase(full).startswith(os.path.normcase(root + os.sep))


class LocalFileStore:
    def __init__(self, options: StorageOptions | str, content_root: str | None = None) -> None:
        """`options` may be a StorageOptions or an absolute root folder (the test/tool form). A relative root is resolved against content_root (default: cwd)."""
        root = options if isinstance(options, str) else options.root
        base = content_root if content_root is not None else os.getcwd()
        self._root = os.path.abspath(os.path.join(base, root))

    def save(self, case_id: str, sha256: str, file_name: str, content: bytes) -> str:
        # Case IDs come from our own counter, but treat the value as untrusted anyway.
        if any(not (c.isalnum() or c == "-") for c in case_id):
            raise ValueError("Unexpected case ID.")

        # The hash prefix makes the name unique within the case; the cleaned original name keeps it recognisable.
        relative = os.path.join("cases", case_id, f"{sha256[:12]}_{safe_file_name.clean(file_name)}")
        full = os.path.abspath(os.path.join(self._root, relative))
        if not _inside(self._root, full):
            raise RuntimeError("Refusing to write outside the storage root.")

        os.makedirs(os.path.dirname(full), exist_ok=True)
        temp = full + ".part"
        with open(temp, "wb") as f:
            f.write(content)
        os.replace(temp, full)
        return relative.replace("\\", "/")

    def read(self, relative_path: str) -> bytes:
        full = os.path.abspath(os.path.join(self._root, relative_path))
        if not _inside(self._root, full):
            raise RuntimeError("Refusing to read outside the storage root.")
        with open(full, "rb") as f:
            return f.read()

from __future__ import annotations

import pytest

from transfer_agent.infrastructure.local_file_store import IFileStore, LocalFileStore, StorageOptions


def test_save_and_read_roundtrip(tmp_path):
    store = LocalFileStore(str(tmp_path))
    rel = store.save("BU-TC-2026-0001", "ab12cd34ef56789", "dir/../transcript.pdf", b"PDF")
    assert rel == "cases/BU-TC-2026-0001/ab12cd34ef56_transcript.pdf"
    assert store.read(rel) == b"PDF"
    assert (tmp_path / "cases" / "BU-TC-2026-0001" / "ab12cd34ef56_transcript.pdf").exists()
    assert not list(tmp_path.rglob("*.part"))
    assert isinstance(store, IFileStore)


def test_relative_root_is_resolved_against_content_root(tmp_path):
    store = LocalFileStore(StorageOptions(root="store"), str(tmp_path))
    rel = store.save("C1", "0" * 12, "a.txt", b"x")
    assert (tmp_path / "store" / rel).read_bytes() == b"x"


def test_rejects_odd_case_ids_and_escapes(tmp_path):
    store = LocalFileStore(str(tmp_path))
    with pytest.raises(ValueError):
        store.save("../evil", "0" * 12, "a.txt", b"x")
    with pytest.raises(RuntimeError):
        store.read("../outside.txt")

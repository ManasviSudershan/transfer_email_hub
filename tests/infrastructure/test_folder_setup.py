from __future__ import annotations

from types import SimpleNamespace

from transfer_agent.data.repositories.status_folder_repository import StatusFolder
from transfer_agent.infrastructure.folder_setup import FolderSetup


class _Mail:
    def __init__(self, existing, creatable):
        self.folders = list(existing)
        self.creatable = creatable
        self.connected = False

    def connect(self):
        self.connected = True

    def list_folders(self):
        return list(self.folders)

    def ensure_folders(self, wanted):
        self.folders += [w for w in wanted if w in self.creatable and w not in self.folders]


def _run(existing, creatable, capsys):
    folders = [StatusFolder("a", "BU/01", None, 1), StatusFolder("b", "BU/02", None, 2)]
    applied = []
    mail = _Mail(existing, creatable)
    ok = FolderSetup.run(mail, SimpleNamespace(apply=lambda: applied.append(1)), SimpleNamespace(get_all=lambda: folders))
    return ok, capsys.readouterr().out, applied, mail


def test_creates_missing_folders_and_reports(capsys):
    ok, out, applied, mail = _run(["bu/01"], {"BU/02"}, capsys)
    assert ok is True and applied == [1] and mail.connected
    assert out.splitlines() == ["exists   BU/01", "created  BU/02", "2 folders in status_folders: 1 created, 1 already existed, 0 missing"]


def test_reports_missing_folders(capsys):
    ok, out, *_ = _run([], set(), capsys)
    assert ok is False and "MISSING  BU/01" in out and out.splitlines()[-1].endswith("0 created, 0 already existed, 2 missing")

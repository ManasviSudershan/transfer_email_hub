from __future__ import annotations

from transfer_agent.data.repositories.case_repository import CaseRecord
from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolder
from transfer_agent.mail.mail_models import MessageRef
from transfer_agent.infrastructure.status_board import StatusBoard

FOLDERS = [StatusFolder(k, f"BU-Transfer/{p}", None, i) for i, (k, p) in enumerate([
    ("intake", "01-Intake"), ("matching", "04-Matching"), ("with_evaluator", "05-With-Evaluator"), ("ready_to_post", "07-Ready-to-Post"),
    ("closed", "08-Closed"), ("quarantine", "99-Quarantine"), ("human_review", "98-Human-Review")])]


class _Mail:
    def __init__(self, listing):
        self.listing = listing
        self.moves = []
        self.listed = []

    def list_messages(self, folder):
        self.listed.append(folder)
        return self.listing.get(folder, [])

    def move(self, folder, uid, destination):
        if uid == 99:
            raise RuntimeError("boom")
        self.moves.append((folder, uid, destination))


class _Folders:
    def get_all(self):
        return FOLDERS


class _Processed:
    def __init__(self, mapping):
        self.mapping = mapping

    def get_case_ids(self, ids):
        return {ProcessedMessageRepository.key(i): self.mapping[ProcessedMessageRepository.key(i)] for i in ids if ProcessedMessageRepository.key(i) in self.mapping}


class _Cases:
    def __init__(self, statuses):
        self.statuses = statuses
        self.calls = 0

    def find(self, case_id):
        self.calls += 1
        s = self.statuses.get(case_id)
        return None if s is None else CaseRecord(case_id, "U", s, "subj", None, None, None)


def test_sweep_moves_emails_to_the_folder_of_the_current_status():
    mail = _Mail({
        "BU-Transfer/01-Intake": [MessageRef("x", 1, "<a>", "s1"), MessageRef("x", 2, "b", "s2"), MessageRef("x", 3, "c", "unknown case"), MessageRef("x", 4, "d", "gone")],
        "BU-Transfer/04-Matching": [MessageRef("x", 5, "e", "already there"), MessageRef("x", 99, "f", "will fail")],
        "BU-Transfer/99-Quarantine": [MessageRef("x", 7, "q", "never swept")],
    })
    processed = _Processed({"a": "C1", "b": "C1", "d": "C2", "e": "C3", "f": "C1"})
    cases = _Cases({"C1": "POSTING_SENT", "C3": "ready_for_evaluator"})
    board = StatusBoard(mail, _Folders(), processed, cases)
    assert board.sweep() == 2
    assert mail.moves == [("BU-Transfer/01-Intake", 1, "BU-Transfer/07-Ready-to-Post"), ("BU-Transfer/01-Intake", 2, "BU-Transfer/07-Ready-to-Post")]
    assert "BU-Transfer/99-Quarantine" not in mail.listed and "BU-Transfer/98-Human-Review" not in mail.listed
    assert cases.calls == 3   # C1, C2 (missing), C3: each looked up once


def test_unknown_status_is_left_alone():
    mail = _Mail({"BU-Transfer/01-Intake": [MessageRef("x", 1, "a", "s")]})
    board = StatusBoard(mail, _Folders(), _Processed({"a": "C1"}), _Cases({"C1": "SOMETHING_ELSE"}))
    assert board.sweep() == 0 and mail.moves == []

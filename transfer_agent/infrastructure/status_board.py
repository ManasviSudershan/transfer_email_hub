"""Port of StatusBoard.cs.

The Gmail folders are the status board: an email is filed when it arrives, but a case moves on afterwards (the syllabus arrives, the packet goes out, the
evaluator decides) without any new email from the student. This sweep moves the case's emails that sit in a status folder (01 to 08) to the folder of the
case's current status, so the board always shows where each case is. The audit and review folders (90, 91, 96 to 99) are never touched.
"""
from __future__ import annotations

import logging

from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.mail.imail_gateway import IMailGateway

log = logging.getLogger(__name__)

# case status -> status_folders key (matched ignoring case)
KEY_FOR_STATUS: dict[str, str] = {
    "INTAKE": "intake", "NEEDS_INFO": "needs_info", "AWAITING_SYLLABUS": "awaiting_syllabus", "MATCHING": "matching",
    "READY_FOR_EVALUATOR": "matching", "WITH_EVALUATOR": "with_evaluator", "DECISION_RECEIVED": "decision_received",
    "READY_TO_POST": "ready_to_post", "POSTING_SENT": "ready_to_post", "CLOSED": "closed", "HUMAN_REVIEW": "human_review",
}

# only these folders are swept: the audit and review folders are targets, never sources
BOARD_KEYS = frozenset(["intake", "needs_info", "awaiting_syllabus", "matching", "with_evaluator", "decision_received", "ready_to_post", "closed"])


class StatusBoard:
    def __init__(self, mail: IMailGateway, folders: StatusFolderRepository, processed: ProcessedMessageRepository, cases: CaseRepository) -> None:
        self._mail = mail
        self._folders = folders
        self._processed = processed
        self._cases = cases

    def sweep(self) -> int:
        """Returns how many emails were moved."""
        all_folders = self._folders.get_all()
        path_of = {f.status_key: f.folder_path for f in all_folders}
        board = [f for f in all_folders if f.status_key in BOARD_KEYS]
        status_of: dict[str, str | None] = {}
        moved = 0

        for folder in board:
            listed = self._mail.list_messages(folder.folder_path)
            if len(listed) == 0:
                continue
            case_of = self._processed.get_case_ids([m.message_id for m in listed])
            for m in listed:
                case_id = case_of.get(ProcessedMessageRepository.key(m.message_id))
                if case_id is None:
                    continue
                if case_id not in status_of:
                    found = self._cases.find(case_id)
                    status_of[case_id] = found.status if found is not None else None
                status = status_of[case_id]
                if status is None:
                    continue
                key = KEY_FOR_STATUS.get(status.upper())
                target = path_of.get(key) if key is not None else None
                if target is None:
                    continue
                if target.lower() == folder.folder_path.lower():
                    continue
                try:
                    self._mail.move(folder.folder_path, m.uid, target)
                    moved += 1
                    log.info('Status board: %s "%s" %s -> %s', case_id, m.subject, folder.folder_path, target)
                except Exception:
                    log.warning('Status board: could not move %s "%s" to %s; it will be tried again.', case_id, m.subject, target, exc_info=True)
        return moved

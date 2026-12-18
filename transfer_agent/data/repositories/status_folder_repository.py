"""Port of StatusFolderRepository.cs: the status -> mailbox folder map lives in SQL Server (status_folders)."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class StatusFolder:
    status_key: str
    folder_path: str
    description: str | None
    sort_order: int


class StatusFolderRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_all(self) -> list[StatusFolder]:
        return map_rows(StatusFolder, self._f.query(
            """SELECT status_key AS StatusKey, folder_path AS FolderPath, description AS Description, sort_order AS SortOrder
              FROM status_folders ORDER BY sort_order"""))

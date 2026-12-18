"""Port of DocumentRepository.cs."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    """status: 'stored' (file saved under the case) or 'rejected' (only the hash and the reason are kept; the file is never written)."""
    case_id: str | None
    message_id: str
    file_name: str
    content_type: str | None
    size_bytes: int
    sha256: str
    status: str
    reject_reason: str | None
    path: str | None


@dataclass(frozen=True, slots=True)
class StoredDocument:
    doc_id: int
    file_name: str
    sha256: str
    path: str
    content_status: str | None
    content_reason: str | None


class DocumentRepository:
    StoredDocument = StoredDocument

    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def record(self, d: DocumentRecord) -> int:
        d = dataclasses.replace(d, file_name=d.file_name[:300] if len(d.file_name) > 300 else d.file_name)
        return int(self._f.scalar(
            """INSERT INTO documents (case_id, message_id, file_name, content_type, size_bytes, sha256, status, reject_reason, path)
              VALUES (@CaseId, @MessageId, @FileName, @ContentType, @SizeBytes, @Sha256, @Status, @RejectReason, @Path)
              RETURNING doc_id""", d))

    def set_content(self, doc_id: int, status: str, reason: str | None) -> None:
        """What the content check found: verified | not_a_transcript | no_courses | scanned | not_readable_yet | school_unknown |
        name_missing | name_uncertain | name_mismatch | needs_looking_at | check_failed. The reason never contains a personal name."""
        self._f.execute(
            "UPDATE documents SET content_status = @status, content_reason = @reason, content_checked_at = now() WHERE doc_id = @docId",
            {"docId": doc_id, "status": status, "reason": reason[:500] if reason is not None and len(reason) > 500 else reason})

    def set_kind(self, doc_id: int, kind: str) -> None:
        """kind: unclassified (default) | syllabus (attached to a course) | unassigned (a syllabus reply file that fits no outstanding course)"""
        self._f.execute("UPDATE documents SET kind = @kind WHERE doc_id = @docId", {"docId": doc_id, "kind": kind})

    def get_info_answer_files(self, case_id: str) -> list[StoredDocument]:
        """Files the student sent in answer to an evaluator's question (kind 'info_answer'), to go with the next packet."""
        return map_rows(StoredDocument, self._f.query(
            """SELECT doc_id AS DocId, file_name AS FileName, sha256 AS Sha256, path AS Path, content_status AS ContentStatus, content_reason AS ContentReason
              FROM documents WHERE case_id = @caseId AND status = 'stored' AND kind = 'info_answer' ORDER BY doc_id""", {"caseId": case_id}))

    def get_stored(self, case_id: str) -> list[StoredDocument]:
        """Stored documents of a case, for listing."""
        return map_rows(StoredDocument, self._f.query(
            """SELECT doc_id AS DocId, file_name AS FileName, sha256 AS Sha256, path AS Path, content_status AS ContentStatus, content_reason AS ContentReason
              FROM documents WHERE case_id = @caseId AND status = 'stored' ORDER BY doc_id""", {"caseId": case_id}))

    def get_pending_review(self, case_id: str) -> list[StoredDocument]:
        """The documents a retry should look at: never checked, or the check failed because of a fault of ours."""
        return [d for d in self.get_stored(case_id) if d.content_status is None or d.content_status == "check_failed"]

    def has_stored(self, case_id: str, sha256: str) -> bool:
        return int(self._f.scalar(
            "SELECT COUNT(*) FROM documents WHERE case_id = @caseId AND sha256 = @sha256 AND status = 'stored'",
            {"caseId": case_id, "sha256": sha256})) > 0

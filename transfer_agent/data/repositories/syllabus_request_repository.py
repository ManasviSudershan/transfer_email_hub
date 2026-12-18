"""Port of SyllabusRequestRepository.cs: which courses a syllabus was asked for, and whether it has arrived. One row per course."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class SyllabusRequest:
    request_id: int
    case_id: str
    course_id: int
    requested_at: datetime
    reminders_sent: int
    status: str


@dataclass(frozen=True, slots=True)
class OpenRequest:
    """A request that is still waiting, with what the student needs to be told about the course."""
    request_id: int
    course_id: int
    code: str | None
    title: str | None
    institution_id: str | None
    school: str | None


@dataclass(frozen=True, slots=True)
class OpenRequestDetail:
    """Every open request of every case, for the reminder check."""
    request_id: int
    case_id: str
    requested_at: datetime
    reminders_sent: int
    code: str | None
    title: str | None
    school: str | None


@dataclass(frozen=True, slots=True)
class ReceivedSyllabus:
    """Where each received syllabus of a case is: a stored document, or a link."""
    course_id: int
    doc_id: int | None
    source_url: str | None


class SyllabusRequestRepository:
    SyllabusRequest = SyllabusRequest
    OpenRequest = OpenRequest
    OpenRequestDetail = OpenRequestDetail
    ReceivedSyllabus = ReceivedSyllabus

    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def add(self, case_id: str, course_id: int) -> None:
        self._f.execute(
            "INSERT INTO syllabus_requests (case_id, course_id) VALUES (@caseId, @courseId) ON CONFLICT (course_id) DO NOTHING",
            {"caseId": case_id, "courseId": course_id})

    def get_by_case(self, case_id: str) -> list[SyllabusRequest]:
        return map_rows(SyllabusRequest, self._f.query(
            """SELECT request_id AS RequestId, case_id AS CaseId, course_id AS CourseId, requested_at AS RequestedAt, reminders_sent AS RemindersSent, status AS Status
              FROM syllabus_requests WHERE case_id = @caseId ORDER BY request_id""", {"caseId": case_id}))

    def get_open(self, case_id: str) -> list[OpenRequest]:
        return map_rows(OpenRequest, self._f.query(
            """SELECT r.request_id AS RequestId, r.course_id AS CourseId, c.code AS Code, c.title AS Title, c.institution_id AS InstitutionId, i.name AS School
              FROM syllabus_requests r
              JOIN courses c ON c.course_id = r.course_id
              LEFT JOIN institutions i ON i.institution_id = c.institution_id
              WHERE r.case_id = @caseId AND r.status = 'requested' ORDER BY r.request_id""", {"caseId": case_id}))

    def mark_received(self, request_id: int, doc_id: int | None, url: str | None) -> bool:
        """The syllabus arrived: as a stored document, or as a link. Only a request that is still open can be completed."""
        return self._f.execute(
            """UPDATE syllabus_requests SET status = 'received', received_at = now(), received_doc_id = @docId, source_url = @url
              WHERE request_id = @requestId AND status = 'requested'""", {"requestId": request_id, "docId": doc_id, "url": url}) > 0

    def get_all_open(self) -> list[OpenRequestDetail]:
        return map_rows(OpenRequestDetail, self._f.query(
            """SELECT r.request_id AS RequestId, r.case_id AS CaseId, r.requested_at AS RequestedAt, r.reminders_sent AS RemindersSent, c.code AS Code, c.title AS Title, i.name AS School
              FROM syllabus_requests r
              JOIN courses c ON c.course_id = r.course_id
              LEFT JOIN institutions i ON i.institution_id = c.institution_id
              WHERE r.status = 'requested' ORDER BY r.case_id, r.request_id"""))

    def mark_reminded(self, case_id: str, level: int, at: datetime) -> None:
        """reminders_sent: 1 and 2 are reminders; 3 means the case was handed to a person."""
        self._f.execute("UPDATE syllabus_requests SET reminders_sent = @level, last_reminder_at = @at WHERE case_id = @caseId AND status = 'requested'",
                        {"caseId": case_id, "level": level, "at": at})

    def get_received(self, case_id: str) -> list[ReceivedSyllabus]:
        return map_rows(ReceivedSyllabus, self._f.query(
            "SELECT course_id AS CourseId, received_doc_id AS DocId, source_url AS SourceUrl FROM syllabus_requests WHERE case_id = @caseId AND status = 'received'",
            {"caseId": case_id}))

    def get_cases_with_unmatched(self) -> list[str]:
        """Cases that have a received syllabus no recommendation has been made for yet (a model failure earlier, or a restart)."""
        return [r[0] for r in self._f.query_rows(
            "SELECT DISTINCT c.case_id FROM courses c JOIN syllabus_requests r ON r.course_id = c.course_id AND r.status = 'received' WHERE c.status = 'SYLLABUS_RECEIVED'")]

"""Port of CourseRepository.cs."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class CourseRow:
    """One course as printed on a document, plus what the rules decided. Credits are exactly as printed (no conversion in
    credits_raw); credits_bu is the converted value from the rules engine."""
    case_id: str
    doc_id: int
    row_no: int
    institution_id: str | None
    format_id: int | None
    code: str | None
    title: str | None
    credits_raw: Decimal | None
    credits_earned: Decimal | None
    calendar: str | None
    grade: str | None
    result: str | None
    term: str | None
    confidence_json: str | None
    parse_flags_json: str | None
    rule_outcome: str
    credits_bu: Decimal | None
    rule_reasons_json: str
    rule_notes_json: str
    evaluator_confirms: bool


@dataclass(frozen=True, slots=True)
class CourseMatchRow:
    """Rows with their database id and match state, for the lookup stage and for listings."""
    course_id: int
    case_id: str
    doc_id: int
    row_no: int
    institution_id: str | None
    code: str | None
    title: str | None
    credits_raw: Decimal | None
    rule_outcome: str
    credits_bu: Decimal | None
    status: str
    bu_course: str | None
    match_source: str | None
    match_detail_json: str | None
    program_flags_json: str | None


class CourseRepository:
    CourseMatchRow = CourseMatchRow

    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def replace_for_document(self, doc_id: int, rows: Sequence[CourseRow]) -> None:
        """Replaces everything stored for the document, so reviewing a document twice never duplicates its courses."""
        with self._f.transaction() as tx:
            tx.execute("DELETE FROM courses WHERE doc_id = @docId", {"docId": doc_id})
            tx.execute_many(
                """INSERT INTO courses (case_id, doc_id, row_no, institution_id, format_id, code, title, credits_raw, credits_earned, calendar, grade, result, term,
                                  confidence_json, parse_flags_json, rule_outcome, credits_bu, rule_reasons_json, rule_notes_json, evaluator_confirms)
              VALUES (@CaseId, @DocId, @RowNo, @InstitutionId, @FormatId, @Code, @Title, @CreditsRaw, @CreditsEarned, @Calendar, @Grade, @Result, @Term,
                      @ConfidenceJson, @ParseFlagsJson, @RuleOutcome, @CreditsBu, @RuleReasonsJson, @RuleNotesJson, @EvaluatorConfirms)""", rows)

    def set_match(self, course_id: int, status: str, bu_course: str | None, source: str, official_id: int | None,
                  detail_json: str | None, program_flags_json: str | None) -> None:
        """What the lookup decided for one course. Status: MATCHED (an approved decision was applied) or MAYBE (a syllabus and an evaluator are needed)."""
        self._f.execute(
            """UPDATE courses SET status = @status, bu_course = @buCourse, match_source = @source, official_id = @officialId,
                     match_detail_json = @detailJson, program_flags_json = @programFlagsJson WHERE course_id = @courseId""",
            {"courseId": course_id, "status": status, "buCourse": bu_course, "source": source, "officialId": official_id,
             "detailJson": detail_json, "programFlagsJson": program_flags_json})

    def set_status(self, course_id: int, status: str) -> None:
        self._f.execute("UPDATE courses SET status = @status WHERE course_id = @courseId", {"courseId": course_id, "status": status})

    def get_for_matching(self, case_id: str) -> list[CourseMatchRow]:
        return map_rows(CourseMatchRow, self._f.query(
            """SELECT course_id AS CourseId, case_id AS CaseId, doc_id AS DocId, row_no AS RowNo, institution_id AS InstitutionId, code AS Code, title AS Title,
                     credits_raw AS CreditsRaw, rule_outcome AS RuleOutcome, credits_bu AS CreditsBu, status AS Status, bu_course AS BuCourse,
                     match_source AS MatchSource, match_detail_json AS MatchDetailJson, program_flags_json AS ProgramFlagsJson
              FROM courses WHERE case_id = @caseId ORDER BY doc_id, row_no""", {"caseId": case_id}))

    def get_by_case(self, case_id: str) -> list[CourseRow]:
        return map_rows(CourseRow, self._f.query(
            """SELECT case_id AS CaseId, doc_id AS DocId, row_no AS RowNo, institution_id AS InstitutionId, format_id AS FormatId, code AS Code, title AS Title,
                     credits_raw AS CreditsRaw, credits_earned AS CreditsEarned, calendar AS Calendar, grade AS Grade, result AS Result, term AS Term,
                     confidence_json AS ConfidenceJson, parse_flags_json AS ParseFlagsJson, rule_outcome AS RuleOutcome, credits_bu AS CreditsBu,
                     rule_reasons_json AS RuleReasonsJson, rule_notes_json AS RuleNotesJson, evaluator_confirms AS EvaluatorConfirms
              FROM courses WHERE case_id = @caseId ORDER BY doc_id, row_no""", {"caseId": case_id}))

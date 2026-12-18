"""Port of EquivalencyRepository.cs: equivalency_official (decisions to reuse) and equivalency_suggested (workbook hints), plus the reuse counters."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from transfer_agent.data.connection import SqlConnectionFactory, map_row, map_rows, to_date
from transfer_agent.data.repositories.format_repository import FormatRepository


@dataclass(frozen=True, slots=True)
class _OfficialRow:
    equivalency_id: int
    institution_id: str
    code_normalised: str
    credits: Decimal | None
    bu_course: str
    bu_credits: Decimal | None
    scope: str
    status: str
    valid_from: object
    valid_to: object
    approved_by: str | None
    approved_at: datetime | None


@dataclass(frozen=True, slots=True)
class InstitutionInfo:
    id: str
    name: str
    verified: bool


@dataclass(frozen=True, slots=True)
class Approval:
    equivalency_id: int
    approved_by: str | None
    approved_at: datetime | None


class EquivalencyRepository:
    InstitutionInfo = InstitutionInfo
    Approval = Approval

    def __init__(self, factory: SqlConnectionFactory, institutions: FormatRepository) -> None:
        self._f = factory
        self._institutions = institutions

    def get_official(self, institution_id: str) -> list["OfficialEquivalency"]:  # noqa: F821
        from transfer_agent.domain.equivalency.equivalency_lookup import OfficialEquivalency

        rows = map_rows(_OfficialRow, self._f.query(
            """SELECT equivalency_id AS EquivalencyId, institution_id AS InstitutionId, code_normalised AS CodeNormalised, credits AS Credits, bu_course AS BuCourse,
                     bu_credits AS BuCredits, scope AS Scope, status AS Status, valid_from AS ValidFrom, valid_to AS ValidTo, approved_by AS ApprovedBy, approved_at AS ApprovedAt
              FROM equivalency_official WHERE institution_id = @institutionId""", {"institutionId": institution_id}))
        return [OfficialEquivalency(r.equivalency_id, r.institution_id, r.code_normalised, r.credits, r.bu_course, r.bu_credits, r.scope, r.status,
                                    to_date(r.valid_from), to_date(r.valid_to), r.approved_by, r.approved_at) for r in rows]

    def get_suggested(self, institution_id: str) -> list["SuggestedEquivalency"]:  # noqa: F821
        """The workbook's hints for a school (Northeastern and NYU). Rows without a code cannot be looked up and are left out."""
        from transfer_agent.domain.equivalency.equivalency_lookup import SuggestedEquivalency

        rows = self._f.query(
            """SELECT institution_id, code, bu_course, match_level, notes
              FROM equivalency_suggested WHERE institution_id = @institutionId AND code IS NOT NULL""", {"institutionId": institution_id})
        return [SuggestedEquivalency(r["institution_id"], r["code"], r["bu_course"], r["match_level"], r["notes"]) for r in rows]

    def get_institutions(self, ids) -> dict[str, InstitutionInfo]:
        lst = list(dict.fromkeys(ids))
        if not lst:
            return {}
        rows = self._f.query("SELECT institution_id AS id, name AS name, profile_status AS status FROM institutions WHERE institution_id IN @list", {"list": lst})
        return {r["id"]: InstitutionInfo(r["id"], r["name"], r["status"] == "verified") for r in rows}

    def record_reuse(self, equivalency_id: int, case_id: str, course_id: int) -> None:
        """A decision was reused: count it, and log that the AI matcher was not needed (the cost-saving metric)."""
        with self._f.session() as s:
            s.execute("UPDATE equivalency_official SET times_reused = times_reused + 1 WHERE equivalency_id = @equivalencyId", {"equivalencyId": equivalency_id})
            s.execute("INSERT INTO reuse_log (case_id, course_id, step, saved_llm_call, detail) VALUES (@caseId, @courseId, 'exact', true, @detail)",
                      {"caseId": case_id, "courseId": course_id, "detail": f"equivalency {equivalency_id}"})

    def seed_demo(self) -> int:
        """Task 1.7: the synthetic approved decisions behind case A1 to A3, plus the two demo schools. Safe to run again: nothing is duplicated."""
        from transfer_agent.domain.equivalency.equivalency_lookup import CourseCode

        lakeshore_id, _ = self._institutions.find_or_create_institution("Lakeshore Community College")
        self._institutions.find_or_create_institution("Harbor College")

        with self._f.session() as s:
            s.execute("UPDATE institutions SET calendar = 'semester', profile_status = 'verified', country = 'US' WHERE institution_id = @id AND calendar IS NULL",
                      {"id": lakeshore_id})
            before = int(s.scalar("SELECT COUNT(*) FROM equivalency_official WHERE institution_id = @id", {"id": lakeshore_id}))
            for code, title, bu, bu_credits in (
                ("MATH 151", "Calculus I", "CAS MA 123", Decimal(4)),
                ("ECON 201", "Principles of Microeconomics", "CAS EC 101", Decimal(4)),
                ("PSYC 101", "General Psychology", "CAS PS 101", Decimal(4)),
            ):
                s.execute(
                    """INSERT INTO equivalency_official (institution_id, code_normalised, code_as_printed, title, credits, bu_course, bu_credits, approved_by, approved_at, scope, status, valid_from, catalog_version, notes)
                  SELECT @inst::text, @code::text, @code::text, @title::text, 4, @bu::text, @buCredits::numeric, 'synthetic seed (Credit Evaluation)', '2025-09-01'::timestamptz, 'reusable', 'active', '2025-01-01'::date, '2025-26', 'synthetic demo decision for case A'
                  WHERE NOT EXISTS (SELECT 1 FROM equivalency_official WHERE institution_id = @inst AND code_normalised = @code AND credits = 4)""",
                    {"inst": lakeshore_id, "code": CourseCode.normalise(code), "title": title, "bu": bu, "buCredits": bu_credits})
            return int(s.scalar("SELECT COUNT(*) FROM equivalency_official WHERE institution_id = @id", {"id": lakeshore_id})) - before

    def add_approved(self, institution_id: str, code_normalised: str, code_as_printed: str | None, title: str | None, credits: Decimal | None,
                     bu_course: str, bu_credits: Decimal | None, approved_by: str, syllabus_hash: str | None, notes: str) -> bool:
        """An approved decision becomes a reusable official equivalency: the next student with the same course at the same school gets it applied
        without a model call or an evaluator. Not added when an active one for this school, code and credits already exists."""
        return self._f.execute(
            """INSERT INTO equivalency_official (institution_id, code_normalised, code_as_printed, title, credits, bu_course, bu_credits, approved_by, approved_at, scope, status, syllabus_hash, notes)
                SELECT @institutionId::text, @codeNormalised::text, @codeAsPrinted::text, @title::text, @credits::numeric, @buCourse::text, @buCredits::numeric, @approvedBy::text, now(), 'reusable', 'active', @syllabusHash::text, @notes::text
                WHERE NOT EXISTS (SELECT 1 FROM equivalency_official WHERE institution_id = @institutionId AND code_normalised = @codeNormalised AND COALESCE(credits, -1) = COALESCE(@credits::numeric, -1) AND status = 'active' AND bu_course = @buCourse)""",
            {"institutionId": institution_id, "codeNormalised": code_normalised, "codeAsPrinted": code_as_printed, "title": title, "credits": credits,
             "buCourse": bu_course, "buCredits": bu_credits, "approvedBy": approved_by, "syllabusHash": syllabus_hash, "notes": notes}) > 0

    def find_approval(self, institution_id: str, code_normalised: str, credits: Decimal | None, bu_course: str) -> Approval | None:
        """Who approved the standing decision that matched a course (the posting list names the approver)."""
        row = self._f.query_one(
            """SELECT equivalency_id AS EquivalencyId, approved_by AS ApprovedBy, approved_at AS ApprovedAt FROM equivalency_official
              WHERE institution_id = @institutionId AND code_normalised = @codeNormalised AND bu_course = @buCourse AND COALESCE(credits, -1) = COALESCE(@credits::numeric, -1) AND status = 'active'
              ORDER BY approved_at DESC NULLS LAST, equivalency_id DESC LIMIT 1""",
            {"institutionId": institution_id, "codeNormalised": code_normalised, "credits": credits, "buCourse": bu_course})
        return None if row is None else map_row(Approval, row)

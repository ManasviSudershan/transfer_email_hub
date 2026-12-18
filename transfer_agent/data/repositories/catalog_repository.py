"""Port of CatalogRepository.cs."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class BuCourseText:
    code: str
    title: str
    description: str
    prerequisites: str | None


class CatalogRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_bu_courses(self, only_missing_outcomes: bool) -> list[BuCourseText]:
        sql = ("""SELECT code AS Code, title AS Title, description AS Description, prerequisites AS Prerequisites
                    FROM catalog_courses
                    WHERE institution_id = 'BU' AND description IS NOT NULL"""
               + (" AND outcomes IS NULL" if only_missing_outcomes else "") + " ORDER BY code")
        return map_rows(BuCourseText, self._f.query(sql))

    def get_bu_catalog(self) -> list["BuCourse"]:  # noqa: F821
        """The BU catalog as the program rules need it: code, program, requirement type (Group C marks BU-only courses) and credits."""
        from transfer_agent.domain.rules.program_rules import BuCourse

        rows = self._f.query(
            "SELECT code AS Code, program AS Program, requirement_type AS RequirementType, credits AS Credits FROM catalog_courses WHERE institution_id = 'BU' ORDER BY code")
        return [BuCourse(r["Code"], r["Program"], r["RequirementType"], r["Credits"]) for r in rows]

    def get_bu_titles(self) -> dict[str, str]:
        rows = self._f.query("SELECT code AS Code, title AS Title FROM catalog_courses WHERE institution_id = 'BU'")
        return {r["Code"]: r["Title"] for r in rows}

    def save_outcomes(self, code: str, outcomes_json: str) -> None:
        self._f.execute(
            "UPDATE catalog_courses SET outcomes = @outcomesJson, outcomes_origin = 'derived' WHERE institution_id = 'BU' AND code = @code",
            {"code": code, "outcomesJson": outcomes_json})

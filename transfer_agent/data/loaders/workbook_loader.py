"""Port of WorkbookLoader.cs: imports the BU course-match workbook (openpyxl instead of ClosedXML)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from transfer_agent.data.connection import SqlConnectionFactory
from transfer_agent.data.schema.schema_migrator import SchemaMigrator


@dataclass(frozen=True, slots=True)
class LoadSummary:
    programs: int
    bu_courses: int
    neu_courses: int
    nyu_courses: int
    suggested: int
    low_confidence: list[str]
    described: int
    outcomes_applied: int


_INSTITUTIONS = (
    ("BU", "Boston University", "BU Courses", "https://www.bu.edu/academics/"),
    ("NEU", "Northeastern University", "Northeastern Courses", "https://catalog.northeastern.edu/"),
    ("NYU", "New York University", "NYU Courses", "https://bulletins.nyu.edu/"),
)

_DASHES = {"", "-", "–", "—"}
_NUMBER = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$|^[+-]?\.\d+$")


def _used_rows(ws) -> list[tuple[Any, ...]]:
    """Rows with any content, header row dropped (ClosedXML ``RowsUsed().Skip(1)``). Each row is padded so cell(n) never fails."""
    rows = [r for r in ws.iter_rows(values_only=True) if any(v is not None and v != "" for v in r)]
    return rows[1:]


def _cell(row: tuple[Any, ...], n: int) -> Any:
    """1-based column access."""
    return row[n - 1] if n - 1 < len(row) else None


def _to_string(v: Any) -> str:
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat(sep=" ") if isinstance(v, datetime) else v.isoformat()
    return str(v)


def _text(v: Any) -> str | None:
    if v is None:
        return None
    s = _to_string(v).strip()
    return None if s in _DASHES else s


def _number(v: Any) -> Decimal | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(repr(v))
    s = _text(v)
    if s is not None and _NUMBER.match(s):
        try:
            return Decimal(s.replace(",", ""))
        except InvalidOperation:  # pragma: no cover
            return None
    return None


def read_programs(ws) -> list[dict[str, Any]]:
    rows = []
    for r in _used_rows(ws):
        area = _text(_cell(r, 1))
        if area is None:
            continue
        peers = [
            {"institution": "NEU", "program": _text(_cell(r, 7)), "school": _text(_cell(r, 8)), "degree": _text(_cell(r, 9)),
             "requirements": _text(_cell(r, 10)), "source": _text(_cell(r, 11))},
            {"institution": "NYU", "program": _text(_cell(r, 12)), "school": _text(_cell(r, 13)), "degree": _text(_cell(r, 14)),
             "requirements": _text(_cell(r, 15)), "source": _text(_cell(r, 16))},
        ]
        rows.append({
            "ProgramArea": area, "BuProgram": _text(_cell(r, 2)), "BuSchool": _text(_cell(r, 3)), "BuDegree": _text(_cell(r, 4)),
            "BuKeyRules": _text(_cell(r, 5)), "BuSourceUrl": _text(_cell(r, 6)), "PeerPrograms": json.dumps(peers, separators=(",", ":")),
            "ProgramMatch": _text(_cell(r, 17)), "Notes": _text(_cell(r, 18)),
        })
    return rows


def read_courses(ws, institution_id: str) -> list[dict[str, Any]]:
    rows = []
    for r in _used_rows(ws):
        code, title = _text(_cell(r, 1)), _text(_cell(r, 2))
        if code is None or title is None:
            continue
        rows.append({
            "InstitutionId": institution_id, "Code": code, "Title": title, "Program": _text(_cell(r, 3)),
            "RequirementType": _text(_cell(r, 4)), "Credits": _number(_cell(r, 5)), "Verified": _text(_cell(r, 6)),
            "Notes": _text(_cell(r, 7)), "SourceUrl": _text(_cell(r, 8)),
        })
    return rows


def read_suggested(ws) -> list[dict[str, Any]]:
    rows = []
    for r in _used_rows(ws):
        bu = _text(_cell(r, 1))
        if bu is None or _text(_cell(r, 2)) is None:
            continue  # skips the footnote row
        notes = _text(_cell(r, 13))
        rows.append({"InstitutionId": "NEU", "Code": _text(_cell(r, 5)), "BuCourse": bu, "MatchLevel": _text(_cell(r, 8)), "Notes": notes})
        rows.append({"InstitutionId": "NYU", "Code": _text(_cell(r, 9)), "BuCourse": bu, "MatchLevel": _text(_cell(r, 12)), "Notes": notes})
    return rows


class WorkbookLoader:
    def __init__(self, factory: SqlConnectionFactory, schema: SchemaMigrator) -> None:
        self._f = factory
        self._schema = schema

    def load(self, workbook_path: str) -> LoadSummary:
        from openpyxl import load_workbook

        self._schema.apply()

        # data_only: formula cells (titles/credits pulled by formula in Course Match) are read from the cached value
        wb = load_workbook(workbook_path, data_only=True)
        try:
            programs = read_programs(wb["Programs"])
            courses = {i[0]: read_courses(wb[i[2]], i[0]) for i in _INSTITUTIONS}
            suggested = read_suggested(wb["Course Match"])
        finally:
            wb.close()

        with self._f.transaction() as tx:
            tx.execute("DELETE FROM equivalency_suggested")
            tx.execute("DELETE FROM programs")

            for inst_id, name, _sheet, url in _INSTITUTIONS:
                tx.execute(
                    """INSERT INTO institutions (institution_id, name, calendar, catalogue_url, profile_status)
                    VALUES (@Id, @Name, 'semester', @Url, 'verified') ON CONFLICT (institution_id) DO NOTHING""", {"Id": inst_id, "Name": name, "Url": url})

            tx.execute_many(
                """INSERT INTO programs (program_area, bu_program, bu_school, bu_degree, bu_key_rules, bu_source_url, peer_programs, program_match, notes)
              VALUES (@ProgramArea, @BuProgram, @BuSchool, @BuDegree, @BuKeyRules, @BuSourceUrl, @PeerPrograms, @ProgramMatch, @Notes)""", programs)

            for lst in courses.values():
                tx.execute_many(
                    """INSERT INTO catalog_courses (institution_id, code, title, program, requirement_type, credits, verified, notes, source_url)
                  VALUES (@InstitutionId, @Code, @Title, @Program, @RequirementType, @Credits, @Verified, @Notes, @SourceUrl)
                  ON CONFLICT (institution_id, code) DO UPDATE SET title = EXCLUDED.title, program = EXCLUDED.program,
                       requirement_type = EXCLUDED.requirement_type, credits = EXCLUDED.credits, verified = EXCLUDED.verified,
                       notes = EXCLUDED.notes, source_url = EXCLUDED.source_url""", lst)

            tx.execute_many(
                """INSERT INTO equivalency_suggested (institution_id, code, bu_course, match_level, notes)
              VALUES (@InstitutionId, @Code, @BuCourse, @MatchLevel, @Notes)""", suggested)

        with self._f.session() as s:
            low = [r[0] for r in s.query_rows(
                "SELECT institution_id || ' ' || code FROM catalog_courses WHERE lower(verified) IS DISTINCT FROM 'yes' ORDER BY institution_id, code")]
            described = int(s.scalar("SELECT COUNT(*) FROM catalog_courses WHERE institution_id = 'BU' AND description IS NOT NULL"))
            with_outcomes = int(s.scalar("SELECT COUNT(*) FROM catalog_courses WHERE institution_id = 'BU' AND outcomes IS NOT NULL"))
        return LoadSummary(len(programs), len(courses["BU"]), len(courses["NEU"]), len(courses["NYU"]), len(suggested), low, described, with_outcomes)

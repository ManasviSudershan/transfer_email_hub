"""Port of BuSyllabusRepository.cs: the simulated BU portal's syllabus store."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Iterable

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class BuSyllabusRow:
    institution_id: str
    course_code: str
    term: str | None
    version: str | None
    title: str | None
    units: Decimal | None
    file_name: str
    size_bytes: int
    sha256: str
    page_count: int
    text_content: str
    pdf: bytes


class SyllabusLoad(Enum):
    ADDED = "Added"
    UNCHANGED = "Unchanged"
    NEW_VERSION = "NewVersion"


@dataclass(frozen=True, slots=True)
class SyllabusCoverage:
    code: str
    title: str
    term: str | None
    version: str | None
    last_updated: datetime | None
    versions: int


@dataclass(frozen=True, slots=True)
class BuSyllabusFile:
    course_code: str
    term: str | None
    version: str | None
    file_name: str
    pdf: bytes


class BuSyllabusRepository:
    """One current PDF per BU course, kept in the database with its extracted text and the history of earlier versions."""

    BuSyllabusFile = BuSyllabusFile

    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def upsert(self, r: BuSyllabusRow) -> SyllabusLoad:
        """Same bytes: nothing to do. A different file for the same course becomes the current version, and the old one is kept as history."""
        with self._f.transaction() as tx:
            existing = tx.query(
                "SELECT sha256 AS sha, is_current AS cur FROM bu_syllabi WHERE institution_id = @InstitutionId AND course_code = @CourseCode", r)
            if any(e["sha"] == r.sha256 and e["cur"] for e in existing):
                # the same file: only its description (term, version, title, units) may have been read better since it was loaded
                tx.execute(
                    "UPDATE bu_syllabi SET term = @Term, version = @Version, title = @Title, units = @Units WHERE institution_id = @InstitutionId AND course_code = @CourseCode AND sha256 = @Sha256", r)
                return SyllabusLoad.UNCHANGED

            tx.execute("UPDATE bu_syllabi SET is_current = false WHERE institution_id = @InstitutionId AND course_code = @CourseCode", r)
            if any(e["sha"] == r.sha256 for e in existing):
                tx.execute(  # an earlier version comes back
                    "UPDATE bu_syllabi SET is_current = true, last_updated = now() WHERE institution_id = @InstitutionId AND course_code = @CourseCode AND sha256 = @Sha256", r)
            else:
                tx.execute(
                    """INSERT INTO bu_syllabi (institution_id, course_code, term, version, title, units, file_name, size_bytes, sha256, page_count, text_content, pdf)
                  VALUES (@InstitutionId, @CourseCode, @Term, @Version, @Title, @Units, @FileName, @SizeBytes, @Sha256, @PageCount, @TextContent, @Pdf)""", r)
        return SyllabusLoad.ADDED if len(existing) == 0 else SyllabusLoad.NEW_VERSION

    def get_coverage(self, institution_id: str) -> list[SyllabusCoverage]:
        """Every catalog course of the institution with its current syllabus (if any)."""
        return map_rows(SyllabusCoverage, self._f.query(
            """SELECT c.code AS Code, c.title AS Title, s.term AS Term, s.version AS Version, s.last_updated AS LastUpdated,
                     (SELECT COUNT(*) FROM bu_syllabi a WHERE a.institution_id = c.institution_id AND a.course_code = c.code) AS Versions
              FROM catalog_courses c
              LEFT JOIN bu_syllabi s ON s.institution_id = c.institution_id AND s.course_code = c.code AND s.is_current = true
              WHERE c.institution_id = @institutionId ORDER BY c.code""", {"institutionId": institution_id}))

    def get_current_text(self, institution_id: str, course_code: str) -> str | None:
        """The current text of a BU course's syllabus, for the matcher."""
        return self._f.scalar(
            "SELECT text_content FROM bu_syllabi WHERE institution_id = @institutionId AND course_code = @courseCode AND is_current = true",
            {"institutionId": institution_id, "courseCode": course_code})

    def get_current_pdf(self, institution_id: str, course_code: str) -> bytes | None:
        v = self._f.scalar(
            "SELECT pdf FROM bu_syllabi WHERE institution_id = @institutionId AND course_code = @courseCode AND is_current = true",
            {"institutionId": institution_id, "courseCode": course_code})
        return None if v is None else bytes(v)

    def get_corpus(self, bu_only_marker: str) -> list["BuCorpusEntry"]:  # noqa: F821
        """Every BU catalog course with the text to search: its official syllabus when it has one, otherwise the bulletin
        description and outcomes. BU-only courses (Group C) are marked so they are never offered."""
        from transfer_agent.domain.matching.candidate_retriever import BuCorpusEntry

        rows = self._f.query(
            """SELECT c.code, c.title, c.credits, c.requirement_type, s.text_content, c.description, c.outcomes
              FROM catalog_courses c
              LEFT JOIN bu_syllabi s ON s.institution_id = c.institution_id AND s.course_code = c.code AND s.is_current = true
              WHERE c.institution_id = 'BU' ORDER BY c.code""")
        result = []
        for r in rows:
            syllabus = r["text_content"]
            text = syllabus if syllabus is not None else f"{r['description'] or ''} {r['outcomes'] or ''}".strip()
            bu_only = len(bu_only_marker) > 0 and bu_only_marker.lower() in (r["requirement_type"] or "").lower()
            result.append(BuCorpusEntry(r["code"], r["title"], r["credits"], text, bu_only, syllabus is not None))
        return result

    def get_catalog_version(self) -> str:
        """Changes whenever any BU syllabus changes: a stored recommendation made against an older catalogue is not reused."""
        shas = [row[0] for row in self._f.query_rows(
            "SELECT course_code || ':' || sha256 FROM bu_syllabi WHERE is_current = true ORDER BY course_code")]
        return hashlib.sha256("|".join(shas).encode("utf-8")).hexdigest()[:16]

    def get_current_files(self, course_codes: Iterable[str]) -> list[BuSyllabusFile]:
        """The current official syllabus files of some BU courses (to attach to an evaluator packet)."""
        codes = list(dict.fromkeys(course_codes))
        if not codes:
            return []
        rows = self._f.query(
            """SELECT course_code, term, version, file_name, pdf
              FROM bu_syllabi WHERE institution_id = 'BU' AND is_current = true AND course_code IN @codes""", {"codes": codes})
        return [BuSyllabusFile(r["course_code"], r["term"], r["version"], r["file_name"], bytes(r["pdf"])) for r in rows]

    def get_all_current_text(self) -> list[tuple[str, str]]:
        """Re-reading the stored text (no files needed): used to refresh the description of every current syllabus."""
        return [(r[0], r[1]) for r in self._f.query_rows(
            "SELECT course_code, text_content FROM bu_syllabi WHERE institution_id = 'BU' AND is_current = true ORDER BY course_code")]

    def update_header(self, course_code: str, term: str | None, version: str | None, title: str | None, units: Decimal | None) -> bool:
        return self._f.execute(
            """UPDATE bu_syllabi SET term = @term, version = @version, title = @title, units = @units
              WHERE institution_id = 'BU' AND course_code = @courseCode AND is_current = true AND (COALESCE(term,'') <> COALESCE(@term::text,'') OR COALESCE(version,'') <> COALESCE(@version::text,'') OR COALESCE(title,'') <> COALESCE(@title::text,'') OR COALESCE(units,-1) <> COALESCE(@units::numeric,-1))""",
            {"courseCode": course_code, "term": term, "version": version, "title": title, "units": units}) > 0

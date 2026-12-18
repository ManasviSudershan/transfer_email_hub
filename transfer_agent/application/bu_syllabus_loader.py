"""Port of Services/BuSyllabusLoader.cs.

Task 1.10: fills the simulated BU syllabus store (table bu_syllabi) from a folder of BU syllabus PDFs named like CAS_CS_112_Syllabus.pdf.
Each file is matched to a BU catalog course by its name, read (text layer), cross-checked against the catalog and the syllabus's own first
page, and stored with its bytes, extracted text, term, version and hash. Running it again changes nothing for a file that has not changed;
a changed file becomes the new current version and the old one stays as history. A file that is not for a BU catalog course is skipped
and reported.
"""
from __future__ import annotations

import os

from transfer_agent.agents.documents import pdf_text_extractor
from transfer_agent.domain.equivalency import bu_syllabus_info
from transfer_agent.domain.equivalency.equivalency_lookup import normalise
from transfer_agent.domain.files import file_hash
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusRepository, BuSyllabusRow, SyllabusLoad
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.application._util import format_up_to_two


class BuSyllabusLoader:
    BuId = "BU"
    BU_ID = "BU"

    def __init__(self, syllabi: BuSyllabusRepository, catalog: CatalogRepository) -> None:
        self._syllabi = syllabi
        self._catalog = catalog

    def load(self, folder: str) -> str:
        lines: list[str] = []
        titles = self._catalog.get_bu_titles()
        credits = self._catalog.get_bu_catalog()
        by_code = {normalise(c.code): c for c in credits}
        added = unchanged = versions = skipped = warned = 0
        seen: set[str] = set()

        names = sorted((n for n in os.listdir(folder) if n.lower().endswith(".pdf") and os.path.isfile(os.path.join(folder, n))),
                       key=lambda n: n.upper())
        for name in names:
            path = os.path.join(folder, name)
            code = bu_syllabus_info.code_from_file_name(name)
            if code is None:
                lines.append(f"  skip   {name}: the name is not a BU course syllabus name (like CAS_CS_112_Syllabus.pdf)")
                skipped += 1
                continue
            course = by_code.get(normalise(code))
            if course is None:
                lines.append(f"  skip   {name}: {code} is not in the BU catalog")
                skipped += 1
                continue

            with open(path, "rb") as fh:
                data = fh.read()
            text = pdf_text_extractor.extract_with_timeout(data)
            if not text.success or text.looks_scanned or text.char_count < 500:
                lines.append(f"  skip   {name}: no readable text layer ({text.error or 'too little text'})")
                skipped += 1
                continue

            head = bu_syllabus_info.parse_header(text.text)
            notes: list[str] = []
            if head.code is not None and head.code != normalise(code):
                notes.append(f"the first page says {head.code}, the file name says {code}")
            if head.title is not None and head.title.lower() != (titles.get(course.code) or head.title).lower():
                notes.append(f'title "{head.title}" differs from the catalog "{titles[course.code]}"')
            if head.units is not None and course.credits is not None and head.units != course.credits:
                notes.append(f"{format_up_to_two(head.units)} units on the syllabus, {format_up_to_two(course.credits)} in the catalog")
            if head.term is None:
                notes.append("no term found on the first page")

            result = self._syllabi.upsert(BuSyllabusRow(self.BuId, course.code, head.term, head.version, head.title, head.units, name, len(data),
                                                        file_hash.sha256_hex(data), text.page_count, text.text, data))
            seen.add(course.code)
            if result == SyllabusLoad.ADDED:
                added += 1
            elif result == SyllabusLoad.UNCHANGED:
                unchanged += 1
            else:
                versions += 1
            if notes:
                warned += 1
            lines.append(f"  {result.value:<9} {course.code:<11} {head.term or '?'} v{head.version or '?'}  {text.page_count} pages  {len(data) // 1024} KB"
                         + (("   CHECK: " + "; ".join(notes)) if notes else ""))

        coverage = self._syllabi.get_coverage(self.BuId)
        missing = [c.code for c in coverage if c.term is None and c.version is None and c.last_updated is None]
        lines.append("")
        lines.append(f"{added} added, {unchanged} unchanged, {versions} new version(s), {skipped} skipped, {warned} with something to check.")
        lines.append(f"BU courses with a current syllabus: {len(coverage) - len(missing)} of {len(coverage)}."
                     + (f" Missing: {', '.join(missing)}." if missing else " Every BU catalog course is covered."))
        return "\n".join(lines)

    # Re-reads term, version, title and units from the text already stored (the PDF files are not needed).
    def refresh(self) -> str:
        changed = 0
        all_ = self._syllabi.get_all_current_text()
        for code, text in all_:
            h = bu_syllabus_info.parse_header(text)
            if self._syllabi.update_header(code, h.term, h.version, h.title, h.units):
                changed += 1
        return f"{changed} of {len(all_)} syllabus description(s) updated from the stored text."

    def coverage(self) -> str:
        rows = self._syllabi.get_coverage(self.BuId)
        lines = []
        for r in rows:
            status = "MISSING" if r.last_updated is None else f"{r.term} v{r.version}, {r.versions} version(s)"
            lines.append(f"  {r.code:<11} {status:<34} {r.title}")
        lines.append(f"{sum(1 for r in rows if r.last_updated is not None)} of {len(rows)} BU courses have a current syllabus.")
        return "\n".join(lines)

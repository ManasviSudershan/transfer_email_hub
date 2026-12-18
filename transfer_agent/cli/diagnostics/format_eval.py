"""Port of FormatEval.cs. Evaluation of the format memory against the database and the model (13 parser calls). It re-learns the six SYNTHETIC schools from
scratch, so it first removes whatever was remembered for exactly those schools and removes it again at the end. Other schools are untouched.
Run with: --format-test"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

from transfer_agent.agents.documents import pdf_text_extractor
from transfer_agent.domain.files import file_hash
from transfer_agent.domain.formats import format_matcher
from transfer_agent.domain.formats.format_signature import FormatStatus
from transfer_agent.cli.diagnostics._common import Checker, attr, enum_is, exit_code, require_repo_root

SCHOOLS = ["Lakeshore Community College", "Harbor College", "Northfield State University", "Thornbury University", "Technische Hochschule Rheinfeld",
           "Cedar Valley University"]

DOCUMENTS = [
    ("Lakeshore_CC_Transcript_Jordan_Lee.pdf", SCHOOLS[0]),
    ("Harbor_College_Transcript_Jordan_Lee.pdf", SCHOOLS[1]),
    ("Northfield_State_Transcript_Riley_Parker.pdf", SCHOOLS[2]),
    ("Thornbury_University_Transcript_Amelia_Whitcombe.pdf", SCHOOLS[3]),
    ("TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", SCHOOLS[4]),
    ("Cedar_Valley_Transcript_Marcus_Okoye.pdf", SCHOOLS[5]),
]


def run_checks(memory: Any, repo: Any, transcripts_dir: str | Path) -> bool:
    t = Checker()
    check = t.check
    directory = Path(transcripts_dir)

    def n(s: str | None) -> str:
        return format_matcher.normalize(s)

    def mine() -> list:
        return [f for f in repo.get_all() if any(n(s) == n(f.institution_name) for s in SCHOOLS)]

    def text(file: str) -> str:
        return pdf_text_extractor.extract((directory / file).read_bytes()).text

    def sha(file: str) -> str:
        return file_hash.sha256_hex((directory / file).read_bytes())

    repo.delete_for_institutions(SCHOOLS)
    try:
        # ---- 1. six different layouts, none seen before: each is learned and stored ----
        print("-- 1. six new layouts are learned")
        learned = {file: memory.parse(text(file), sha(file)) for file, _school in DOCUMENTS}

        stored = mine()
        check(all(enum_is(r.kind, "New") for r in learned.values()), "every layout is reported as NEW", ", ".join(r.kind.name for r in learned.values()))
        check(len(stored) == 6, "six formats are now remembered in the database", f"{len(stored)} stored")
        check(len({f.fingerprint for f in stored}) == 6, "each has its own fingerprint")
        check(len({f.institution_id for f in stored}) == 6, "each school got its own institution row")
        check(all(f.status == FormatStatus.UNVERIFIED for f in stored), "all start unverified (staff confirm them once)")
        check(all(len(f.signature.column_headers) >= format_matcher.MIN_HEADERS for f in stored), "each remembers at least three column headings",
              " // ".join(f"{f.label}: {'|'.join(f.signature.column_headers)}" for f in stored))

        # no student data may be stored, only the template
        forbidden = ["Jordan", "Riley", "Amelia", "Lukas", "Marcus", "Parker", "Whitcombe", "Brandt", "Okoye", "Lee,",
                     "LCC0048213", "04417823", "230-418-77", "4471920", "1000-5521-88", "H-26-114597"]
        for key in ("Case_A_expected.json", "Case_C_expected.json", "Case_D_expected.json", "Case_E_expected.json", "Case_F_expected.json"):
            root = json.loads((directory / key).read_text(encoding="utf-8"))
            if isinstance(root, list):
                courses = [c for i in root for term in i["terms"] for c in term["courses"]]
            else:
                courses = root["courses"]
            forbidden.extend(c["title"] for c in courses)
        blob = json.dumps([dataclasses.asdict(f.signature) for f in stored])
        leaks = [x for x in forbidden if x.lower() in blob.lower()]
        check(not leaks, "the stored templates contain no student names, ids or course titles", ", ".join(leaks) if leaks else None)

        # ---- 2. the same documents again: recognised, not duplicated ----
        print("-- 2. the same layouts are recognised")
        again = [(file, memory.parse(text(file), sha(file))) for file in (DOCUMENTS[0][0], DOCUMENTS[3][0], DOCUMENTS[5][0])]
        after_two = mine()
        check(all(enum_is(r.kind, "Known") for _f, r in again), "all three are reported as KNOWN", ", ".join(r.kind.name for _f, r in again))
        check(all(r.format.format_id == learned[f].format.format_id for f, r in again), "each maps to the format learned in step 1")
        check(len(after_two) == 6, "nothing was duplicated", f"{len(after_two)} stored")
        check(all(f.times_seen == 2 for f in after_two if any(r.format.format_id == f.format_id for _f, r in again)), "the seen-counter went from 1 to 2")
        check(all(not r.report.needs_review for _f, r in again), "known formats parse as cleanly as before (hints did no harm)")

        # ---- 3. a different student, same registrar template ----
        print("-- 3. a different student's document, same template")
        other = (text(DOCUMENTS[0][0]).replace("Jordan A. Lee", "Priya K. Nair").replace("LCC0048213", "LCC0077123")
                 .replace("Calculus I", "Statistics I").replace("Data Structures", "Operating Systems"))
        r3 = memory.parse(other, None)
        check(enum_is(r3.kind, "Known") and r3.format.format_id == learned[DOCUMENTS[0][0]].format.format_id,
              "recognised as the same format without knowing the student", f"{r3.kind.name} {r3.format.label if r3.format else None}")

        # ---- 4. same school, redesigned template ----
        print("-- 4. the same school with a redesigned template")
        redesigned = (text(DOCUMENTS[0][0]).replace("CREDITS", "UNITS").replace("GRADE PTS", "POINTS").replace("QUAL PTS", "QP")
                      .replace("COURSE", "SUBJECT").replace("TITLE", "DESCRIPTION"))
        before = mine()
        r4 = memory.parse(redesigned, None)
        after4 = mine()
        check(enum_is(r4.kind, "New"), "a redesigned template is NEW, not forced onto the old one", f"{r4.kind.name} {r4.format.label if r4.format else None}")
        check(len(after4) == len(before) + 1, "one more format is remembered", f"{len(after4)}")
        check(r4.format is not None and r4.format.institution_id == learned[DOCUMENTS[0][0]].format.institution_id,
              "...under the SAME institution row (the school was already known)")

        # ---- 5. a remembered calendar is trusted only once staff have verified it ----
        print("-- 5. calendar trust")
        silent = (text(DOCUMENTS[1][0]).replace("Quarter", "Term").replace("QUARTER", "TERM").replace("quarter", "term").replace("QTR UNITS", "UNITS"))
        harbor = learned[DOCUMENTS[1][0]].format
        r5a = memory.parse(silent, None)
        check(enum_is(r5a.kind, "Known") and r5a.format.format_id == harbor.format_id, "the Harbor template is still recognised when the word 'quarter' is gone", r5a.kind.name)
        check(r5a.effective_calendar == r5a.outcome.transcript.calendar, "unverified: only what the document says counts, the remembered calendar is not used",
              f"parsed {r5a.outcome.transcript.calendar}, effective {r5a.effective_calendar}")
        repo.set_status(harbor.format_id, FormatStatus.VERIFIED, "quarter", "format-test")
        r5b = memory.parse(silent, None)
        check(r5b.effective_calendar == "quarter", "after staff verify the format, a silent document is read as quarter",
              f"parsed {r5b.outcome.transcript.calendar}, effective {r5b.effective_calendar}")
    finally:
        repo.delete_for_institutions(SCHOOLS)

    print("ALL PASS (the six synthetic schools were removed again)" if t.failures == 0 else f"{t.failures} FAILED (the six synthetic schools were removed again)")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    attr(container, "schema_migrator").apply()
    root = require_repo_root()
    if root is None:
        return 0
    return exit_code(run_checks(attr(container, "format_memory"), attr(container, "format_repository"), root / "data" / "synthetic" / "transcripts"))

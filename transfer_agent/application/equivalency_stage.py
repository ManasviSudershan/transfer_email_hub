"""Port of Services/EquivalencyStage.cs.

Task 4.1: for every eligible course of a case, look for a decision BU already made (equivalency_official). An exact, approved, in-date,
reusable hit is applied automatically (MATCHED); anything else is a MAYBE, with the workbook's suggestions attached as hints. Then the
program rules (task 3.4) run over the whole set of matched courses. Pure lookups against SQL Server: no AI, no email.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.equivalency import equivalency_lookup
from transfer_agent.domain.equivalency.equivalency_lookup import LookupKind
from transfer_agent.domain.rules import program_rules
from transfer_agent.domain.rules.program_rules import MappedCourse, ProgramSeverity
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.application._util import to_json

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class StageResult:
    matched: int
    maybe: int
    skipped: int
    case_status: str
    summary: str


class EquivalencyStage:
    def __init__(self, courses: CourseRepository, equivalencies: EquivalencyRepository, catalog: CatalogRepository,
                 cases: CaseRepository, rules: RulesConfigRepository, clock: Clock) -> None:
        self._courses = courses
        self._equivalencies = equivalencies
        self._catalog = catalog
        self._cases = cases
        self._rules = rules
        self._clock = clock

    def run(self, case_id: str, student_program: str | None, current_case_status: str) -> StageResult:
        today = self._clock.today()
        rows = self._courses.get_for_matching(case_id)
        official_cache: dict = {}
        suggested_cache: dict = {}
        matched = maybe = skipped = 0

        # Only courses the rules found eligible are looked up, and only once: a row that already has a match state is left alone,
        # so running the stage again never double-counts a reuse.
        for row in (r for r in rows if r.rule_outcome == "eligible" and r.status == "PARSED"):
            if row.institution_id is None:
                skipped += 1
                continue
            if row.institution_id not in official_cache:
                official_cache[row.institution_id] = self._equivalencies.get_official(row.institution_id)
            if row.institution_id not in suggested_cache:
                suggested_cache[row.institution_id] = self._equivalencies.get_suggested(row.institution_id)
            official = official_cache[row.institution_id]
            suggested = suggested_cache[row.institution_id]

            result = equivalency_lookup.lookup(official, suggested, row.institution_id, row.code, row.credits_raw, today)
            detail = to_json({
                "reason": result.reason,
                "kind": result.kind.name,
                "suggestions": [{"bu_course": s.bu_course, "match_level": s.match_level, "notes": s.notes} for s in result.suggestions],
                "near": {"bu_course": result.official.bu_course, "credits": result.official.credits} if result.kind == LookupKind.NearMiss else None,
            })

            if result.applied:
                self._courses.set_match(row.course_id, "MATCHED", result.official.bu_course, "official", result.official.equivalency_id, detail, None)
                self._equivalencies.record_reuse(result.official.equivalency_id, case_id, row.course_id)
                matched += 1
            else:
                source = {LookupKind.NearMiss: "official-near", LookupKind.Hint: "suggested"}.get(result.kind, "none")
                self._courses.set_match(row.course_id, "MAYBE", None, source, None, detail, None)
                maybe += 1

        # Program rules look at the whole case at once (caps and residency count courses together), over every matched course.
        config = self._rules.load()
        current = self._courses.get_for_matching(case_id)
        matched_rows = [r for r in current if r.status == "MATCHED" and r.bu_course is not None]
        if matched_rows:
            bu = {c.code: c for c in self._catalog.get_bu_catalog()}
            mappings = [MappedCourse(r.code or "?", bu[r.bu_course], r.credits_bu) for r in matched_rows if r.bu_course in bu]
            flags = program_rules.evaluate(student_program or "", mappings, config)
            for r in matched_rows:
                mine = flags.for_(r.code or "?", r.bu_course)
                json = None if not mine else to_json([{"kind": f.kind.name, "severity": f.severity.name, "message": f.message} for f in mine])
                # A blocked mapping (Group C, BU only) cannot stand: the course goes back to a Maybe for an evaluator.
                if any(f.severity == ProgramSeverity.Block for f in mine):
                    self._courses.set_match(r.course_id, "MAYBE", r.bu_course, "official-blocked", None, r.match_detail_json, json)
                    matched -= 1
                    maybe += 1
                elif json != r.program_flags_json:
                    self._courses.set_match(r.course_id, "MATCHED", r.bu_course, r.match_source or "official", None, r.match_detail_json, json)

        # A case is ready to post only when every course is matched; anything else is still being worked on. A person's hold is never undone.
        after = self._courses.get_for_matching(case_id)
        if current_case_status == "HUMAN_REVIEW":
            status = "HUMAN_REVIEW"
        elif after and all(r.status == "MATCHED" for r in after):
            status = "READY_TO_POST"
        elif any(r.status in ("MAYBE", "MATCHED") for r in after):
            status = "MATCHING"
        else:
            status = current_case_status
        if status != current_case_status:
            self._cases.set_status(case_id, status)

        summary = f"{matched} matched automatically, {maybe} maybe" + (f", {skipped} not looked up (school unknown)" if skipped > 0 else "")
        log.info("Equivalency lookup for %s: %s; case is %s", case_id, summary, status)
        return StageResult(matched, maybe, skipped, status, summary)

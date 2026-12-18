"""Port of Services/MatchingStage.cs.

Phase 5: for every course whose syllabus has arrived (SYLLABUS_RECEIVED), find the BU courses it most resembles in the official BU
syllabi (5.1, 5.9), let the model compare them with quoted evidence (5.2), check the answer in code (5.3, 5.4), reuse an earlier answer
for the same syllabus (5.6), and store a recommendation for the evaluator. The course becomes MATCH_PROPOSED. Nothing is decided here:
a person approves (phase 6).
"""
from __future__ import annotations

import json
import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from transfer_agent.agents import course_matcher
from transfer_agent.agents.course_matcher import ICourseMatcher, MatchModelUsage
from transfer_agent.agents.documents import pdf_text_extractor
from transfer_agent.domain.equivalency import equivalency_lookup
from transfer_agent.domain.files import file_hash
from transfer_agent.domain.matching import candidate_retriever, match_validator
from transfer_agent.domain.matching.match_models import (
    Band, BuCandidate, InjectionScan, MatchDecision, MatchInput, MatchKind, MatchSettings, ModelMatch,
)
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusRepository
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.course_repository import CourseMatchRow, CourseRepository
from transfer_agent.data.repositories.document_repository import DocumentRepository, StoredDocument
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.llm_usage_repository import LlmUsageRepository, LlmUsageRow
from transfer_agent.data.repositories.match_repository import CourseMatchRecord, MatchRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.syllabus_request_repository import ReceivedSyllabus, SyllabusRequestRepository
from transfer_agent.application._util import to_json

if TYPE_CHECKING:
    from transfer_agent.infrastructure.local_file_store import IFileStore

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MatchRunResult:
    matched: int
    from_cache: int
    model_calls: int
    needs_reading: int
    summary: str


def _dec(settings: Mapping[str, str], key: str, default: Decimal) -> Decimal:
    v = settings.get(key)
    if v is None:
        return default
    try:
        x = Decimal(v.strip().replace(",", ""))
    except InvalidOperation:
        return default
    return x if x.is_finite() else default


def _millis(td) -> int:
    return int(td.total_seconds() * 1000)


class MatchingStage:
    def __init__(self, courses: CourseRepository, requests: SyllabusRequestRepository, documents: DocumentRepository, files: "IFileStore",
                 bu: BuSyllabusRepository, equivalencies: EquivalencyRepository, rules: RulesConfigRepository, matches: MatchRepository,
                 cases: CaseRepository, matcher: ICourseMatcher, usage_log: LlmUsageRepository | None = None) -> None:
        self._courses = courses
        self._requests = requests
        self._documents = documents
        self._files = files
        self._bu = bu
        self._equivalencies = equivalencies
        self._rules = rules
        self._matches = matches
        self._cases = cases
        self._matcher = matcher
        self._usage_log = usage_log

    # Every case that has a syllabus waiting for a recommendation (the periodic sweep).
    # only_cases limits the sweep to those cases (used by tests, which must never touch a real student's case).
    def run_pending(self, only_cases: Collection[str] | None = None) -> str:
        done: list[str] = []
        for case_id in self._requests.get_cases_with_unmatched():
            if only_cases is None or case_id in only_cases:
                done.append(f"{case_id}: {self.run_for_case(case_id).summary}")
        return "nothing waiting for a recommendation" if not done else "; ".join(done)

    def run_for_case(self, case_id: str) -> MatchRunResult:
        rows = [r for r in self._courses.get_for_matching(case_id) if r.status == "SYLLABUS_RECEIVED"]
        if not rows:
            return MatchRunResult(0, 0, 0, 0, "no course is waiting for a recommendation")

        settings = {r.key: r.value for r in self._rules.get_all()}
        cfg = MatchSettings(_dec(settings, "match.min_coverage", Decimal("0.6")), int(_dec(settings, "match.min_evidence", Decimal(2))),
                            int(_dec(settings, "match.top_k", Decimal(6))))
        min_score = float(_dec(settings, "match.min_score", Decimal(str(candidate_retriever.MIN_SCORE))))
        marker = settings.get("program.group_c.marker") or ""

        corpus = self._bu.get_corpus(marker)
        catalog_version = self._bu.get_catalog_version()
        received = {r.course_id: r for r in self._requests.get_received(case_id)}
        stored = {d.doc_id: d for d in self._documents.get_stored(case_id)}
        suggested_cache: dict = {}

        matched = from_cache = calls = unreadable = 0
        for row in rows:
            try:
                text, sha, problem, source = self._read_syllabus(received.get(row.course_id), stored)
                if problem is not None:
                    self._save_unreadable(row, problem, source, sha, catalog_version)
                    unreadable += 1
                    continue

                key_inst = row.institution_id or ""
                if key_inst not in suggested_cache:
                    suggested_cache[key_inst] = [] if row.institution_id is None else self._equivalencies.get_suggested(row.institution_id)
                suggested = suggested_cache[key_inst]
                norm_code = equivalency_lookup.normalise(row.code)
                hints = [s.bu_course for s in suggested if equivalency_lookup.normalise(s.code) == norm_code]

                candidates = candidate_retriever.retrieve(corpus, text, row.title, hints, cfg.top_k, min_score)
                match_input = MatchInput(text, row.code, row.title, row.credits_bu, candidates, InjectionScan.suspicious(text))

                if not candidates:
                    none = MatchDecision(MatchKind.Elective, None, None, [], Band.Medium,
                                         "Nothing in the BU catalogue resembles this course closely enough to compare, so it is proposed as an elective.", [],
                                         ["No BU syllabus shares enough subject matter with this course (search score below the threshold)."], [],
                                         match_input.injection_suspected)
                    self._save(row, none, candidates, "none", sha, catalog_version, None)
                    matched += 1
                    continue

                key = file_hash.sha256_hex(
                    f"{course_matcher.PROMPT_VERSION}|{catalog_version}|{match_validator.norm(text)}|{','.join(c.code for c in candidates)}".encode("utf-8"))
                usage: MatchModelUsage | None = None
                src = "ai"
                cached = self._matches.get_cached(key)
                if cached is not None:
                    model: ModelMatch = course_matcher.to_model_match(json.loads(cached))
                    src = "cache"
                    from_cache += 1
                else:
                    result = self._matcher.compare(match_input)
                    model, usage = result.match, result.usage
                    calls += 1
                    if self._usage_log is not None:
                        self._usage_log.record(LlmUsageRow(case_id, "match", usage.model, usage.input_tokens, usage.output_tokens,
                                                           usage.cached_tokens, _millis(usage.elapsed), row.code))
                    self._matches.save_cache(key, result.raw, usage.model)

                decision = match_validator.validate(model, match_input, cfg)
                self._save(row, decision, candidates, src, sha, catalog_version, usage)
                matched += 1
            except Exception as ex:
                # A fault of ours (model or network): the course stays SYLLABUS_RECEIVED and the sweep tries again.
                log.warning("Matching %s in %s failed; it will be retried.", row.code, case_id, exc_info=ex)

        # Every course either decided, proposed, or not eligible: the case is ready for an evaluator.
        all_rows = self._courses.get_for_matching(case_id)
        waiting = sum(1 for r in all_rows if r.status in ("AWAITING_SYLLABUS", "SYLLABUS_RECEIVED", "MAYBE"))
        the_case = self._cases.find(case_id)
        if waiting == 0 and matched + unreadable > 0 and the_case is not None and the_case.status in ("MATCHING", "AWAITING_SYLLABUS"):
            self._cases.set_status(case_id, "READY_FOR_EVALUATOR")

        return MatchRunResult(matched, from_cache, calls, unreadable,
                              f"{matched} recommendation(s) made ({calls} model call(s), {from_cache} reused), {unreadable} need a person to read the syllabus")

    def _read_syllabus(self, received: ReceivedSyllabus | None, stored: Mapping[int, StoredDocument]
                       ) -> tuple[str | None, str | None, str | None, str]:
        """Returns (text, sha, problem, source)."""
        if received is None:
            return None, None, "no syllabus is recorded for this course", "unreadable"
        if received.doc_id is None:
            return None, None, f"the student sent a link ({received.source_url}); a person needs to read the page", "link"
        doc = stored.get(received.doc_id)
        if doc is None:
            return None, None, "the stored file is missing", "unreadable"
        if not doc.file_name.rstrip(". ").lower().endswith(".pdf"):
            return None, doc.sha256, f"{doc.file_name} is a Word file, which cannot be read automatically yet", "unreadable"
        data = self._files.read(doc.path)
        extract = pdf_text_extractor.extract_with_timeout(data)
        if not extract.success or extract.looks_scanned or extract.char_count < 300:
            return None, doc.sha256, f"{doc.file_name} has no readable text (a scan or an empty file)", "unreadable"
        return extract.text, doc.sha256, None, "ai"

    def _save_unreadable(self, row: CourseMatchRow, problem: str, source: str, sha: str | None, catalog_version: str) -> None:
        d = MatchDecision(MatchKind.NeedsReview, None, None, [], Band.Low, f"A person needs to read this course's syllabus: {problem}.", [], [problem], [], False)
        self._save(row, d, [], "link" if source == "link" else "unreadable", sha, catalog_version, None)

    def _save(self, row: CourseMatchRow, d: MatchDecision, offered: list[BuCandidate], source: str, sha: str | None,
              catalog_version: str, usage: MatchModelUsage | None) -> None:
        self._matches.save(CourseMatchRecord(
            row.case_id, row.course_id, d.kind.name, d.bu_course, d.closest_bu_course,
            None if not d.combined_with else to_json(d.combined_with), d.confidence.name, d.summary,
            to_json(d), to_json([{"code": c.code, "title": c.title, "score": c.score, "matched_terms": c.matched_terms, "from_hint": c.from_hint} for c in offered]),
            source, sha, catalog_version,
            usage.model if usage else None, usage.input_tokens if usage else None, usage.output_tokens if usage else None,
            usage.cached_tokens if usage else None))
        self._courses.set_status(row.course_id, "MATCH_PROPOSED")

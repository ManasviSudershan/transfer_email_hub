import json
from decimal import Decimal

import pytest

from transfer_agent.agents.documents.pdf_text_extractor import PdfExtraction
from transfer_agent.domain.matching.candidate_retriever import BuCorpusEntry
from transfer_agent.data.repositories.document_repository import StoredDocument
from transfer_agent.data.repositories.syllabus_request_repository import ReceivedSyllabus
from transfer_agent.application import matching_stage
from transfer_agent.application.matching_stage import MatchingStage

from .fakes import (
    FakeBu, FakeCases, FakeCourses, FakeEquivalencies, FakeFiles, FakeMatcher, FakeMatches, FakeRequests, FakeRules, FakeDocuments, match_row,
)

CASE = "BU-TC-2026-0001"
SYLLABUS = ("Introduction to programming. Variables, loops, functions, recursion, sorting algorithms, data structures. " * 6)
CORPUS = [BuCorpusEntry("CAS CS 111", "Introduction to Computer Science", Decimal(4), SYLLABUS, False, True),
          BuCorpusEntry("CAS HI 101", "World History", Decimal(4), "Empires trade revolution medieval modern history of the world " * 5, False, True)]


@pytest.fixture(autouse=True)
def pdf_text(monkeypatch):
    def fake(data: bytes):
        text = data.decode("utf-8", errors="ignore")
        return PdfExtraction(True, text, 1, 1, len(text), len(text) < 300, None, [])
    monkeypatch.setattr(matching_stage.pdf_text_extractor, "extract_with_timeout", fake)


def stage(rows, received, files, stored, corpus=CORPUS, settings=None, matcher=None, case_status="AWAITING_SYLLABUS", usage_log=None):
    cases = FakeCases()
    cases.add(CASE, case_status)
    docs = FakeDocuments()
    docs.stored = stored
    courses = FakeCourses(rows)
    matches = FakeMatches()
    matcher = matcher or FakeMatcher()
    s = MatchingStage(courses, FakeRequests(received, [CASE]), docs, FakeFiles(files), FakeBu(corpus), FakeEquivalencies(),
                      FakeRules({"match.min_score": "0", **(settings or {})}), matches, cases, matcher, usage_log)
    return s, courses, matches, matcher, cases


def stored_doc(doc_id=1, name="cs101.pdf", path="p/cs101.pdf"):
    return StoredDocument(doc_id, name, "sha-" + str(doc_id), path, None, None)


def test_nothing_waiting():
    s, *_ = stage([match_row(1, status="MAYBE")], {}, {}, [])
    r = s.run_for_case(CASE)
    assert (r.matched, r.model_calls, r.summary) == (0, 0, "no course is waiting for a recommendation")


def test_course_without_a_recorded_syllabus_needs_a_person_and_case_moves_on():
    s, courses, matches, matcher, cases = stage([match_row(1)], {}, {}, [])
    r = s.run_for_case(CASE)
    assert r.needs_reading == 1 and r.matched == 0
    rec = matches.saved[0]
    assert (rec.kind, rec.confidence, rec.source, rec.bu_course) == ("NeedsReview", "Low", "unreadable", None)
    assert rec.summary == "A person needs to read this course's syllabus: no syllabus is recorded for this course."
    assert courses.statuses == {1: "MATCH_PROPOSED"}
    assert matcher.calls == 0
    assert cases.statuses == [(CASE, "READY_FOR_EVALUATOR")]
    assert r.summary == "0 recommendation(s) made (0 model call(s), 0 reused), 1 need a person to read the syllabus"


def test_link_and_word_file_and_scan_are_unreadable_with_their_reasons():
    rows = [match_row(1), match_row(2), match_row(3)]
    received = {1: ReceivedSyllabus(1, None, "https://example.edu/s"), 2: ReceivedSyllabus(2, 2, None), 3: ReceivedSyllabus(3, 3, None)}
    stored = [stored_doc(2, "cs101.docx", "p/2"), stored_doc(3, "scan.pdf", "p/3")]
    s, _, matches, _, _ = stage(rows, received, {"p/3": b"tiny"}, stored)
    r = s.run_for_case(CASE)
    assert r.needs_reading == 3
    by_course = {m.course_id: m for m in matches.saved}
    assert by_course[1].source == "link" and "the student sent a link (https://example.edu/s)" in by_course[1].summary
    assert by_course[2].source == "unreadable" and "cs101.docx is a Word file" in by_course[2].summary
    assert by_course[3].syllabus_sha == "sha-3" and "scan.pdf has no readable text" in by_course[3].summary


def test_model_is_called_once_checked_saved_and_then_reused_from_the_cache():
    rows = [match_row(1)]
    received = {1: ReceivedSyllabus(1, 1, None)}
    files = {"p/cs101.pdf": SYLLABUS.encode()}
    s, courses, matches, matcher, cases = stage(rows, received, files, [stored_doc()], case_status="MATCHING")

    r = s.run_for_case(CASE)
    assert (r.matched, r.model_calls, r.from_cache) == (1, 1, 0)
    rec = matches.saved[0]
    assert rec.source == "ai" and rec.model == "fake-model" and (rec.input_tokens, rec.output_tokens, rec.cached_tokens) == (10, 5, 0)
    assert rec.catalog_version == "v1" and rec.syllabus_sha == "sha-1"
    # the model only recommended an elective, so the validator keeps that
    assert rec.kind == "Elective"
    decision = json.loads(rec.decision_json)
    assert decision["kind"] == 2   # System.Text.Json writes enums as numbers (Elective = 2)
    assert "CAS CS 111" in {c["code"] for c in json.loads(rec.candidates_json)}
    assert courses.statuses[1] == "MATCH_PROPOSED"
    assert cases.statuses == [(CASE, "READY_FOR_EVALUATOR")]
    assert len(matches.cache) == 1

    # a second syllabus with identical text: answered from match_cache, no model call
    s2 = MatchingStage(FakeCourses(rows), FakeRequests(received), s._documents, FakeFiles(files), s._bu, FakeEquivalencies(),
                       FakeRules({"match.min_score": "0"}), matches, cases, matcher)
    r2 = s2.run_for_case(CASE)
    assert (r2.model_calls, r2.from_cache, r2.matched) == (0, 1, 1)
    assert matcher.calls == 1
    assert matches.saved[1].source == "cache" and matches.saved[1].model is None


def test_nothing_resembles_the_course_no_model_call_and_an_elective_is_proposed():
    rows = [match_row(1)]
    s, _, matches, matcher, _ = stage(rows, {1: ReceivedSyllabus(1, 1, None)}, {"p/cs101.pdf": SYLLABUS.encode()}, [stored_doc()],
                                      corpus=[CORPUS[1]], settings={"match.min_score": "25"})
    r = s.run_for_case(CASE)
    assert matcher.calls == 0 and r.matched == 1
    rec = matches.saved[0]
    assert (rec.kind, rec.confidence, rec.source) == ("Elective", "Medium", "none")
    assert "was not offered" not in rec.decision_json
    assert "No BU syllabus shares enough subject matter" in rec.decision_json


def test_a_model_failure_leaves_the_course_for_the_sweep(caplog):
    class Failing(FakeMatcher):
        def compare(self, input):
            raise RuntimeError("model down")

    rows = [match_row(1)]
    s, courses, matches, _, cases = stage(rows, {1: ReceivedSyllabus(1, 1, None)}, {"p/cs101.pdf": SYLLABUS.encode()}, [stored_doc()], matcher=Failing())
    r = s.run_for_case(CASE)
    assert (r.matched, r.needs_reading) == (0, 0)
    assert matches.saved == [] and courses.statuses == {}
    assert cases.statuses == []   # a course is still waiting, so the case does not move
    assert "Matching CS 101 in" in caplog.text


def test_run_pending_lists_each_case_or_says_nothing_waiting():
    s, *_ = stage([match_row(1, status="MAYBE")], {}, {}, [])
    assert s.run_pending(only_cases=["BU-TC-9999-0001"]) == "nothing waiting for a recommendation"
    assert s.run_pending() == f"{CASE}: no course is waiting for a recommendation"


def test_settings_parsing():
    assert matching_stage._dec({"k": " 0.75 "}, "k", Decimal(1)) == Decimal("0.75")
    assert matching_stage._dec({"k": "abc"}, "k", Decimal(1)) == Decimal(1)
    assert matching_stage._dec({}, "k", Decimal(1)) == Decimal(1)
    assert matching_stage._dec({"k": "NaN"}, "k", Decimal(2)) == Decimal(2)

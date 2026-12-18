from datetime import datetime
from types import SimpleNamespace

from transfer_agent.domain.clock import FixedClock
from transfer_agent.application.document_reviewer import (
    AnalysisKind, DocumentAnalysis, DocumentReviewer, LiveDocumentAnalyzer, ReviewDocument, ReviewStudent, outcome_name,
)
from transfer_agent.domain.rules.rules_engine import Eligibility

from .fakes import FakeCases, FakeDocuments, FakeSender, FakeTemplates

CASE = "BU-TC-2026-0001"


class Analyzer:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    def analyze(self, content, file_name, sha256):
        if self.error:
            raise self.error
        return self.result


def reviewer(analyzer, status="INTAKE"):
    cases = FakeCases()
    rec = cases.add(CASE, status)
    docs = FakeDocuments()
    sender = FakeSender()
    r = DocumentReviewer(analyzer, docs, cases, None, None, None, None, FakeTemplates(), sender, FixedClock(datetime(2026, 3, 5)))
    return r, rec, docs, cases, sender


STUDENT = ReviewStudent("Ada Lovelace", "s@example.edu", "Fall 2025", "CS")


def test_word_file_is_not_readable_yet_and_goes_to_a_person():
    r, rec, docs, cases, sender = reviewer(Analyzer(DocumentAnalysis(AnalysisKind.Unsupported, None, None)))
    out = r.review(rec, STUDENT, [ReviewDocument(5, "t.docx", b"x", "sha")])
    assert docs.content[0][:2] == (5, "not_readable_yet")
    assert (out.folder_key, out.case_status) == ("human_review", "HUMAN_REVIEW")
    assert cases.statuses == [(CASE, "HUMAN_REVIEW")]
    assert out.summary.startswith("0 document(s) verified, 1 held (NotReadableYet), 0 course(s) saved")


def test_a_fault_of_ours_defers_the_check_and_holds_nothing():
    r, rec, docs, cases, sender = reviewer(Analyzer(error=RuntimeError("model down")))
    out = r.review(rec, STUDENT, [ReviewDocument(5, "t.pdf", b"x", "sha")])
    assert docs.content == [(5, "check_failed", "RuntimeError")]
    assert out.deferred and (out.folder_key, out.case_status) == ("intake", "INTAKE")
    assert out.summary == "0 document(s) verified, 0 held (), 0 course(s) saved, 1 check(s) deferred"
    assert cases.statuses == [] and sender.messages == []


def test_a_persons_hold_is_never_undone_by_a_later_review():
    r, rec, *_ = reviewer(Analyzer(error=RuntimeError("x")), status="HUMAN_REVIEW")
    out = r.review(rec, STUDENT, [ReviewDocument(5, "t.pdf", b"x", "sha")])
    assert (out.folder_key, out.case_status) == ("human_review", "HUMAN_REVIEW")


def test_outcome_names():
    assert [outcome_name(e) for e in Eligibility] == ["eligible", "needs_review", "not_eligible", "no_credit", "pending_final_grade"]


def test_live_analyzer_only_reads_pdfs():
    a = LiveDocumentAnalyzer(memory=None)
    assert a.analyze(b"x", "t.DOCX", "s").kind == AnalysisKind.Unsupported
    assert a.analyze(b"", "t.pdf", "s").kind == AnalysisKind.Text   # an empty file cannot be read: no transcript, not a scan

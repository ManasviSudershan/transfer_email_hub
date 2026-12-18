"""The stand-ins of the integration tools (ported from the nested classes of IntakeTest.cs): a recording mailbox, a matcher that must not be called, a
late-bound packet dispatcher, a scripted decision interpreter, a scripted matcher and a fake document analyzer. IntakeTest re-exports them."""
from __future__ import annotations

import dataclasses
import json
from datetime import timedelta
from decimal import Decimal
from typing import Any, Iterable, Sequence

from transfer_agent.agents.course_matcher import MatchModelResult, MatchModelUsage
from transfer_agent.domain.decisions.idecision_interpreter import InterpretationResult
from transfer_agent.domain.decisions.reply_parser import DecisionAction, ReplyLine
from transfer_agent.domain.matching.match_models import CandidateAssessment, ModelMatch, OverlapEvidence
from transfer_agent.domain.parsing.parse_validator import ParseReport
from transfer_agent.domain.parsing.parsed_transcript import FieldConfidence, ParsedCourse, ParsedTranscript
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.application.document_reviewer import AnalysisKind, DocumentAnalysis
from transfer_agent.application.packet_stage import PacketRunResult


class RecordingGateway:
    """A mailbox that only records what would have been done. Sends, copies, moves and folder creation are kept in lists; reading the mailbox is not
    supported (the tools never read it)."""

    def __init__(self) -> None:
        self.sent: list[OutboundMessage] = []
        self.copies: list[tuple[str, int, str]] = []
        self.moves: list[tuple[str, int, str]] = []
        self.ensured: list[str] = []

    def send(self, message: OutboundMessage) -> str:
        self.sent.append(message)
        return f"recorded-{len(self.sent)}@test.invalid"

    def copy(self, folder: str, uid: int, destination: str) -> None:
        self.copies.append((folder, uid, destination))

    def move(self, folder: str, uid: int, destination: str) -> None:
        self.moves.append((folder, uid, destination))

    def ensure_folders(self, folders: Iterable[str]) -> None:
        self.ensured.extend(folders)

    # the C# stand-in threw NotSupportedException from ConnectAsync; connecting to nothing is harmless, so it is allowed here
    def connect(self) -> None:
        return None

    def close(self) -> None:
        return None

    def _unsupported(self, *a: Any, **k: Any) -> Any:
        raise NotImplementedError("the recording gateway cannot read a mailbox")

    list_folders = count_messages = list_messages = get_message = append = wait_for_new_mail = _unsupported


class NoModelMatcher:
    """Stands in for the model where the tests send junk bytes as syllabi, so the model must never be asked; a call is a failure."""

    def __init__(self) -> None:
        self.calls = 0

    def compare(self, input: Any) -> Any:
        self.calls += 1
        raise RuntimeError("the model must not be called in this test")


class LateDispatcher:
    """The info-answer stage's packet dispatcher, whose real packet stage is plugged in once the scenarios that need it have built it."""

    def __init__(self) -> None:
        self.inner: Any = None

    def run_for_case(self, case_id: str) -> PacketRunResult:
        return PacketRunResult(0, 0, "no packet stage in this run") if self.inner is None else self.inner.run_for_case(case_id)


class CannedInterpreter:
    """Reads a free-text reply from a script (no model): "looks fine ... 112" means approve CAS CS 112 for C1."""

    def interpret(self, reply_text: str, items: Sequence[Any]) -> InterpretationResult:
        lines = [ReplyLine(1, DecisionAction.Approve, "CAS CS 112", "C1: APPROVE CAS CS 112")] if "looks fine" in reply_text.lower() else []
        return InterpretationResult(lines=lines)


def mc_wrong_case(case_id: str) -> str:
    """A different case id: the last character changed (or a 9 appended to a very short one)."""
    if len(case_id) > 4:
        return case_id[:-1] + ("8" if case_id[-1] == "9" else "9")
    return case_id + "9"


def quote(text: str, starts_with: str, words: int) -> str:
    """A quote copied from a real text: `words` words from where `starts_with` first occurs (or the start text itself when it does not occur)."""
    i = text.lower().find(starts_with.lower())
    if i < 0:
        return starts_with
    return " ".join(text[i:].split()[:words])


def _json_default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return float(o)
    raise TypeError(type(o).__name__)


class CannedMatcher:
    """A model that answers from a script, quoting the real texts so the checks can pass (or, in "bad" mode, trying to cheat)."""

    def __init__(self, student_text: str = "") -> None:
        self.student_text = student_text
        self.calls = 0
        self.mode = "good"   # good | bad | down

    def compare(self, input: Any) -> MatchModelResult:
        self.calls += 1
        if self.mode == "down":
            raise ConnectionError("the model is not reachable")
        student = input.student_text
        code = input.student_code or ""
        if code.startswith("CS 12"):
            # introductory course, nothing close enough: an elective with no BU course named
            match = ModelMatch([], "elective", None, [], "medium", ["introductory level"], "canned answer: elective, no close BU course")
        elif code.startswith("BIOL"):
            bi = next(c for c in input.candidates if c.code == "CAS BI 108")
            match = ModelMatch([CandidateAssessment("CAS BI 108", [
                OverlapEvidence("cells", quote(student, "cell structure", 5), quote(bi.full_text, "cell & molecular", 4)),
                OverlapEvidence("genetics", quote(student, "DNA replication", 3), quote(bi.full_text, "molecular genetics", 3)),
                OverlapEvidence("heredity", quote(student, "Mendelian", 4), quote(bi.full_text, "Mendelian", 3))], [], "same", Decimal("0.8"), "equivalent")],
                "equivalent", "CAS BI 108", [], "high", ["same topics"], "canned answer")
        else:
            cs112 = next(c for c in input.candidates if c.code == "CAS CS 112")
            good = self.mode == "good"
            if good:
                trees = quote(cs112.full_text, "Trees", 1)
                overlap = [OverlapEvidence("linked lists and stacks", quote(student, "linked lists", 6), quote(cs112.full_text, "linked lists", 4)),
                           OverlapEvidence("trees", quote(student, "binary search trees", 4), trees if len(trees) >= 6 else "Trees and more"),
                           OverlapEvidence("hashing", quote(student, "hash tables", 3), quote(cs112.full_text, "Tables and hashing", 3))]
            else:
                overlap = [OverlapEvidence("invented", "this sentence is not in the syllabus at all", "neither is this one in the BU course")]
            bu = "CAS CS 112" if good else "CAS CS 320"
            match = ModelMatch([CandidateAssessment(bu, overlap, [], "same", Decimal("0.9"), "equivalent")], "equivalent", bu, [], "high", ["same topics"], "canned answer")
        raw = json.dumps(dataclasses.asdict(match), default=_json_default)
        return MatchModelResult(match, MatchModelUsage("canned", 100, 50, 0, timedelta(0)), raw)


class FakeAnalyzer:
    """Stands in for the document reader. The file name picks what the "document" is; by default it is a good transcript in the sender's own name."""

    def __init__(self) -> None:
        self.name = ""
        self.down = True            # the "boom" document fails while down
        self.lakeshore_id: str | None = None
        self.harbor_id: str | None = None

    @staticmethod
    def _sure() -> FieldConfidence:
        return FieldConfidence(0.99, 0.99, 0.99, 0.99, 0.99)

    def _transcript(self, type_: str = "transcript", name: str | None = None) -> ParsedTranscript:
        return ParsedTranscript(type_, 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, name if name is not None else self.name, 0.99, None,
                                [ParsedCourse("MATH 151", "Calculus I", Decimal(4), "A-", "Fall 2025", self._sure())])

    def analyze(self, content: bytes, file_name: str, sha256: str) -> DocumentAnalysis:
        f = file_name.lower()
        sure = self._sure()
        if "boom" in f and self.down:
            raise ConnectionError("the model is not reachable")
        if "harbor_case" in f:
            ht = ParsedTranscript("transcript", 0.99, "Harbor College", 0.99, "quarter", 0.95, self.name, 0.99, None,
                                  [ParsedCourse("CS 12", "Introduction to Programming", Decimal(4), "B+", "Winter Quarter 2026", sure)])
            return DocumentAnalysis(AnalysisKind.Text, ht, ParseReport([]), "quarter", None, self.harbor_id)
        if "lakeshore_bio" in f:
            bt = ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, self.name, 0.99, None,
                                  [ParsedCourse("CIS 210", "Data Structures", Decimal(4), "B", "Spring Semester 2026", sure),
                                   ParsedCourse("BIOL 220", "Cell and Genetic Biology", Decimal(4), "B+", "Spring Semester 2026", sure)])
            return DocumentAnalysis(AnalysisKind.Text, bt, ParseReport([]), "semester", None, self.lakeshore_id)
        if "lakeshore_case" in f or "lakeshore_groupc" in f:
            # a Lakeshore transcript: three courses BU already approved, one it has not (or, for the Group C file, one that maps to a BU-only course)
            rows = [("CIS 350", "Computer Systems")] if "groupc" in f else [("MATH 151", "Calculus I"), ("ECON 201", "Principles of Microeconomics"),
                                                                           ("PSYC 101", "General Psychology"), ("CIS 210", "Data Structures")]
            lt = ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, self.name, 0.99, None,
                                  [ParsedCourse(c, t, Decimal(4), "B+", "Fall 2025", sure) for c, t in rows])
            return DocumentAnalysis(AnalysisKind.Text, lt, ParseReport([]), "semester", None, self.lakeshore_id)
        if f.endswith(".docx"):
            return DocumentAnalysis(AnalysisKind.Unsupported, None, None)
        if "scan" in f:
            return DocumentAnalysis(AnalysisKind.Scanned, None, None)
        t = self._transcript("syllabus") if "syllabus" in f else self._transcript(name="Riley M. Parker") if "someone_else" in f else self._transcript()
        return DocumentAnalysis(AnalysisKind.Text, t, ParseReport([]), "semester")

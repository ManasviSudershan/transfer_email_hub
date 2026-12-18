"""Port of Services/CaseSnapshot.cs: everything the status email, the posting list and the closing email need to know about one case, read once."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from transfer_agent.domain.status.status_report import CourseState, StatusCourse
from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.decision_repository import ConfirmedDecision, DecisionRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository, SenderIdentity
from transfer_agent.data.repositories.match_repository import MatchRepository
from transfer_agent.data.repositories.packet_repository import PacketRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.application._util import to_title_case


@dataclass(frozen=True, slots=True)
class CourseSnapshot:
    course_id: int
    code: str
    title: str | None
    school: str
    term: str | None
    grade: str | None
    credits_raw: Decimal | None
    calendar: str | None
    status: str
    rule_outcome: str
    credits_bu: Decimal | None
    bu_course: str | None
    match_source: str | None
    institution_id: str | None
    first_rule_reason: str | None
    decision: ConfirmedDecision | None
    requested_at: datetime | None
    packet_sent_at: datetime | None
    proposed_bu_course: str | None


@dataclass(frozen=True, slots=True)
class CaseSnapshot:
    case: CaseRecord
    student: SenderIdentity | None
    courses: Sequence[CourseSnapshot]


class CaseSnapshotLoader:
    def __init__(self, cases: CaseRepository, identities: IdentityRepository, courses: CourseRepository, decisions: DecisionRepository,
                 requests: SyllabusRequestRepository, packets: PacketRepository, matches: MatchRepository,
                 equivalencies: EquivalencyRepository) -> None:
        self._cases = cases
        self._identities = identities
        self._courses = courses
        self._decisions = decisions
        self._requests = requests
        self._packets = packets
        self._matches = matches
        self._equivalencies = equivalencies

    def load(self, case_id: str) -> CaseSnapshot | None:
        the_case = self._cases.find(case_id)
        if the_case is None:
            return None
        student = None if the_case.bu_id is None else self._identities.find_by_bu_id(the_case.bu_id)

        printed = {(c.doc_id, c.row_no): c for c in self._courses.get_by_case(case_id)}
        rows = self._courses.get_for_matching(case_id)
        confirmed: dict[int, ConfirmedDecision] = {}
        for d in self._decisions.get_confirmed_by_case(case_id):
            confirmed[d.course_id] = d   # the last one wins
        asked = {r.course_id: r.requested_at for r in self._requests.get_by_case(case_id)}
        sent: dict[int, object] = {}
        for p in self._packets.get_by_case(case_id):
            if p.sent_at is not None and p.packet_id not in sent:
                sent[p.packet_id] = p
        sent_at = max((p.sent_at for p in sent.values()), default=None)
        proposals = {m.course_id: m for m in self._matches.get_by_case(case_id)}
        schools = self._equivalencies.get_institutions([r.institution_id for r in rows if r.institution_id is not None])

        result: list[CourseSnapshot] = []
        for r in rows:
            p = printed.get((r.doc_id, r.row_no))
            reason: str | None = None
            try:
                parsed = json.loads((p.rule_reasons_json if p is not None else None) or "[]")
                if isinstance(parsed, list) and parsed and isinstance(parsed[0], str):
                    reason = parsed[0]
            except ValueError:
                pass
            school = (to_title_case(schools[r.institution_id].name.lower())
                      if r.institution_id is not None and r.institution_id in schools else "your school")
            proposal = proposals.get(r.course_id)
            result.append(CourseSnapshot(
                r.course_id, r.code if r.code is not None else "?", r.title, school, p.term if p else None, p.grade if p else None,
                r.credits_raw, p.calendar if p else None, r.status, r.rule_outcome, r.credits_bu, r.bu_course, r.match_source, r.institution_id,
                reason, confirmed.get(r.course_id), asked.get(r.course_id), sent_at,
                (proposal.bu_course or proposal.closest_course) if proposal is not None else None))
        return CaseSnapshot(the_case, student, result)

    # The state a student is told about, from the stored status and rule outcome.
    @staticmethod
    def state_of(c: CourseSnapshot) -> CourseState:
        s = c.status
        if s in ("MATCHED", "APPROVED"):
            return CourseState.Secured
        if s == "ELECTIVE":
            return CourseState.Elective
        if s == "DENIED":
            return CourseState.Denied
        if s == "WITH_EVALUATOR":
            return CourseState.WithEvaluator
        if s == "INFO_REQUESTED":
            return CourseState.NeedsStudent
        if s == "AWAITING_SYLLABUS":
            return CourseState.AwaitingSyllabus
        return CourseState.NotEligible if c.rule_outcome in ("not_eligible", "no_credit") else CourseState.Reviewing

    @staticmethod
    def to_status_course(c: CourseSnapshot, bu_titles: Mapping[str, str]) -> StatusCourse:
        state = CaseSnapshotLoader.state_of(c)
        bu_course = None if c.status == "ELECTIVE" else c.bu_course
        d = c.decision
        decided = d.credits if d is not None and d.credits is not None else c.credits_bu
        credits = decided if state in (CourseState.Elective, CourseState.Secured) else None
        note = None
        if state == CourseState.Denied:
            text = d.text if d is not None else None
            note = ("the BU faculty member did not approve credit for this course" if text is None or not text.strip()
                    else f"the BU faculty member did not approve credit ({text})")
        elif state == CourseState.NotEligible:
            note = c.first_rule_reason if c.first_rule_reason is not None else "it does not meet the transfer rules"
        if state == CourseState.AwaitingSyllabus:
            since = c.requested_at
        elif state in (CourseState.WithEvaluator, CourseState.NeedsStudent):
            since = c.packet_sent_at
        else:
            since = None
        return StatusCourse(c.code, c.title, c.school, state, credits, bu_course,
                            bu_titles.get(bu_course) if bu_course is not None else None, note, since)

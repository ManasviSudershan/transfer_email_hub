"""Plan section 5: the routing rules, checked in order, first match wins. Pure code, no AI, no I/O."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from transfer_agent.domain.routing.auto_mail_detector import AutoMailKind, AutoMailVerdict


class SenderRole(Enum):
    Unknown = 0
    Student = 1
    Evaluator = 2


class CaseTagStatus(Enum):
    """How the case tag in the subject relates to the sender (resolved from the database by the caller)."""

    NONE = 0
    Unknown = 1
    OwnedBySender = 2
    OwnedByOther = 3


class RouteAction(Enum):
    """What an agent should do next. Folder moves are decided by status_key; actions are carried out by the agents."""

    Ignore = 0
    AlertStaff = 1
    CaptureDecision = 2
    MatchSyllabus = 3
    IntakeAndParse = 4
    ReplyNeedsInfo = 5
    ReplyUnknownSender = 6
    AnswerStatus = 7
    NewInstitution = 8
    HumanReview = 9
    ClosePosted = 10


@dataclass(frozen=True, slots=True)
class RouteDecision:
    """status_key is a key of the status_folders table (intake, needs_info, ...). None means "leave it where it is"."""

    rule: str
    status_key: str | None
    action: RouteAction
    reason: str


@dataclass(frozen=True, slots=True)
class InboundFacts:
    auto: AutoMailVerdict
    auth_passed: bool
    has_unsafe_attachment: bool
    has_attachment: bool
    has_readable_document: bool
    sender: SenderRole
    has_decision_tag: bool
    decision_token_valid: bool
    case_tag: CaseTagStatus
    has_course_link: bool = False     # a web link next to a course code: a syllabus sent as a link (task 4.3)
    has_posted_command: bool = False  # a line "POSTED <case id>" (task 7.3)
    sender_is_staff: bool = False     # the sender is a Credit Evaluation staff address


@dataclass(frozen=True, slots=True)
class ParseFacts:
    institution_known: bool
    low_confidence: bool


def route_inbound(f: InboundFacts) -> RouteDecision:
    # R1: auto-reply, bounce, newsletter -> ignore. The system's own mail is filed with the outbound audit copies.
    if f.auto.is_auto:
        if f.auto.kind == AutoMailKind.OwnMessage:
            return RouteDecision("R1", "outbound_log", RouteAction.Ignore, f.auto.reason)
        return RouteDecision("R1", "quarantine", RouteAction.Ignore, f"{f.auto.kind.name}: {f.auto.reason}")

    # R2: failed sender authentication, or an executable / macro attachment.
    if not f.auth_passed:
        return RouteDecision("R2", "quarantine", RouteAction.AlertStaff, "sender failed SPF/DKIM/DMARC or Authentication-Results is missing")
    if f.has_unsafe_attachment:
        return RouteDecision("R2", "quarantine", RouteAction.AlertStaff, "executable or macro-enabled attachment")

    # R3: an evaluator decision reply. R3b (added for the forged-reply demo): a decision tag from anyone or anything else.
    if f.has_decision_tag:
        if f.sender == SenderRole.Evaluator and f.decision_token_valid:
            return RouteDecision("R3", "evaluator_replies", RouteAction.CaptureDecision, "evaluator on the allowlist with a valid decision token")
        return RouteDecision(
            "R3b", "quarantine", RouteAction.AlertStaff,
            "decision tag from a sender not on the evaluator allowlist" if f.sender != SenderRole.Evaluator else "decision tag with an invalid token")

    # R11: Credit Evaluation staff close a case they have posted. The same words from anyone else are a forged close and are quarantined.
    if f.has_posted_command:
        if f.sender_is_staff:
            return RouteDecision("R11", "closed", RouteAction.ClosePosted, "POSTED reply from Credit Evaluation staff")
        return RouteDecision("R11b", "quarantine", RouteAction.AlertStaff, "POSTED command from a sender who is not Credit Evaluation staff")

    if f.case_tag != CaseTagStatus.NONE:
        if f.case_tag != CaseTagStatus.OwnedBySender:
            return RouteDecision(
                "R10", "human_review", RouteAction.HumanReview,
                "case tag does not match any case" if f.case_tag == CaseTagStatus.Unknown else "case tag belongs to a different student")

        # R4: syllabus (or any document) for the sender's own case.
        if f.has_readable_document or f.has_course_link:
            return RouteDecision("R4", "matching", RouteAction.MatchSyllabus,
                                 "document received for an open case" if f.has_readable_document else "course link received for an open case")
        # R9: a free-text question about the sender's own case.
        if not f.has_attachment:
            return RouteDecision("R9", None, RouteAction.AnswerStatus, "question about an existing case")
        return RouteDecision("R6", "needs_info", RouteAction.ReplyNeedsInfo, "attachment could not be read (type or size)")

    # Evaluators only ever send decision replies; anything else from them is for a person.
    if f.sender == SenderRole.Evaluator:
        return RouteDecision("R10", "human_review", RouteAction.HumanReview, "evaluator mail without a decision tag")

    # R6: new email with no usable attachment (the plan checks R6 before R7).
    if not f.has_readable_document:
        return RouteDecision("R6", "needs_info", RouteAction.ReplyNeedsInfo,
                             "attachment could not be read (type or size)" if f.has_attachment else "no attachment")

    # R5 / R7: a readable document from a known student starts a case; from anyone else it gets "use your registered email".
    if f.sender == SenderRole.Student:
        return RouteDecision("R5", "intake", RouteAction.IntakeAndParse, "new submission from an admitted student")
    return RouteDecision("R7", "needs_info", RouteAction.ReplyUnknownSender, "sender is not in the admitted-student roster")


def route_post_parse(f: ParseFacts) -> list[RouteDecision]:
    """Rules that can only be applied after the parser has run (R5b, R8). All matches are returned, in plan order;
    the first one decides the folder, the others are extra actions. An empty list means the case stays in 01-Intake."""
    decisions: list[RouteDecision] = []
    if not f.institution_known:
        decisions.append(RouteDecision("R5b", "new_institution", RouteAction.NewInstitution,
                                       "school not in the institution list; create an unverified profile and keep processing"))
    if f.low_confidence:
        decisions.append(RouteDecision("R8", "human_review", RouteAction.HumanReview, "parser confidence below threshold on at least one field"))
    return decisions

"""Port of Services/FactsBuilder.cs: turns a downloaded message into the plain facts the router needs."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from transfer_agent.domain.decisions import posted_command
from transfer_agent.domain.equivalency import syllabus_matcher
from transfer_agent.domain.routing import attachment_policy, authentication_results, auto_mail_detector, subject_tags
from transfer_agent.domain.routing.router import CaseTagStatus, InboundFacts, SenderRole
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository
from transfer_agent.mail.mail_models import InboundMessage
from transfer_agent.mail.mail_options import MailOptions


@runtime_checkable
class ICaseDirectory(Protocol):
    """Resolves the case tag in a subject against the sender."""

    def resolve(self, case_id: str | None, sender_email: str) -> CaseTagStatus: ...


class DbCaseDirectory:
    def __init__(self, cases: CaseRepository) -> None:
        self._cases = cases

    def resolve(self, case_id: str | None, sender_email: str) -> CaseTagStatus:
        if case_id is None:
            return CaseTagStatus.NONE
        owner = self._cases.get_owner_email(case_id)
        if owner is None:
            return CaseTagStatus.Unknown
        return CaseTagStatus.OwnedBySender if owner.lower() == sender_email.strip().lower() else CaseTagStatus.OwnedByOther


def _header(headers, name: str) -> str | None:
    """A header by name, ignoring case (plain dicts as well as CaseInsensitiveHeaders)."""
    for k, v in headers.items():
        if k.lower() == name.lower():
            return v
    return None


class FactsBuilder:
    def __init__(self, identities: IdentityRepository, cases: ICaseDirectory, options: MailOptions,
                 verifier=None, staff=None) -> None:
        """verifier: IDecisionVerifier or None; staff: IStaffDirectory or None."""
        self._identities = identities
        self._cases = cases
        self._options = options
        self._verifier = verifier
        self._staff = staff

    def build(self, m: InboundMessage) -> InboundFacts:
        auto = auto_mail_detector.detect(m.headers, m.from_address, m.subject, self._options.user)
        auth = authentication_results.parse(_header(m.headers, "Authentication-Results"))

        identity = self._identities.find(m.from_address)
        # An address on both lists is treated as an evaluator: the stricter path.
        role = SenderRole.Evaluator if identity.is_evaluator else SenderRole.Student if identity.is_student else SenderRole.Unknown

        decision_token = subject_tags.find_decision_token(m.subject)
        case_tag = self._cases.resolve(subject_tags.find_case_id(m.subject), m.from_address)

        return InboundFacts(
            auto=auto,
            auth_passed=auth.passed,
            has_unsafe_attachment=any(attachment_policy.is_unsafe(a.file_name, a.content_type) for a in m.attachments),
            has_attachment=len(m.attachments) > 0,
            has_readable_document=any(attachment_policy.is_readable_document(a.file_name, len(a.content)) for a in m.attachments),
            sender=role,
            has_decision_tag=decision_token is not None,
            decision_token_valid=decision_token is not None and self._verifier is not None and self._verifier.verify(decision_token, m.from_address),
            case_tag=case_tag,
            has_course_link=syllabus_matcher.has_course_link(m.text_body),
            has_posted_command=posted_command.has(m.text_body, m.subject),
            sender_is_staff=self._staff is not None and self._staff.is_staff(m.from_address),
        )

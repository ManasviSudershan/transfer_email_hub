"""Port of GuardedMailSender.cs: the only way agents send mail. Applies the outbound circuit breaker, then records the result in outbound_log."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from transfer_agent.domain.routing import outbound_rules
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.mail.imail_gateway import IMailGateway
from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.mail.mail_options import MailOptions

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SendOutcome:
    sent: bool
    message_id: str | None
    blocked_reason: str | None


class GuardedMailSender:
    def __init__(self, mail: IMailGateway, log: OutboundLogRepository, options: MailOptions) -> None:
        self._mail = mail
        self._log = log
        self._options = options

    def send(self, message: OutboundMessage, kind: str, case_id: str | None = None) -> SendOutcome:
        recent = self._log.count_sent_last_hour(message.to) if outbound_rules.MAX_PER_RECIPIENT_PER_HOUR > 0 else 0
        decision = outbound_rules.check(message.to, self._options.user, recent, outbound_rules.MAX_PER_RECIPIENT_PER_HOUR)
        if not decision.allowed:
            logger.warning("Send blocked to %s: %s", message.to, decision.reason)
            self._log.record(message.to, message.subject, None, kind, True, decision.reason, case_id)
            return SendOutcome(False, None, decision.reason)

        message_id = self._mail.send(message)
        self._log.record(message.to, message.subject, message_id, kind, False, None, case_id)
        return SendOutcome(True, message_id, None)

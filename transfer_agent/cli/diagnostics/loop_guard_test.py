"""Port of LoopGuardTest.cs. Task 2.4 integration test: GuardedMailSender + outbound_log against the database, with a stub gateway so no real mail is sent.
Run with: --loop-guard-test"""
from __future__ import annotations

from typing import Any

from transfer_agent.mail.mail_models import OutboundMessage
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.cli.diagnostics._common import Checker, attr, exit_code, load, short_tag


class CountingGateway:
    """A gateway that only counts sends; every other operation is not supported."""

    def __init__(self) -> None:
        self.sent = 0

    def send(self, message: OutboundMessage) -> str:
        self.sent += 1
        return f"stub-{self.sent}@test.invalid"

    def _unsupported(self, *a: Any, **k: Any) -> Any:
        raise NotImplementedError

    connect = list_folders = count_messages = ensure_folders = list_messages = get_message = copy = move = append = wait_for_new_mail = _unsupported

    def close(self) -> None:
        return None


def run_checks(factory: Any) -> bool:
    t = Checker()

    def check(ok: bool, what: str) -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {what}")
        if not ok:
            t.failures += 1

    own = "bu.transfer.intake@gmail.com"
    daemon = "mailer-daemon@googlemail.com"
    gateway = CountingGateway()
    log = OutboundLogRepository(factory)
    sender_cls = load("GuardedMailSender", "transfer_agent.infrastructure.guarded_mail_sender")
    sender = sender_cls(gateway, log, MailOptions(user=own))
    tag = short_tag()
    student = f"looptest-{tag}@test.invalid"
    other = f"looptest-{tag}-b@test.invalid"
    marker = f"looptest-{tag}"

    try:
        # The per-recipient rate limit is switched off (OutboundRules.MaxPerRecipientPerHour = 0): repeated mail to one address is delivered.
        attempts = 40
        outcomes = [sender.send(OutboundMessage(student, "Re: status " + marker, "body"), "status") for _ in range(attempts)]
        sent_count = sum(1 for o in outcomes if o.sent)
        check(all(o.sent for o in outcomes) and gateway.sent == attempts,
              f"no rate limit: all {attempts} messages to one recipient were sent (sent {sent_count}, gateway {gateway.sent})")
        check(sender.send(OutboundMessage(other, "Receipt " + marker, "body"), "receipt").sent, "a different recipient is delivered to as well")

        # the other safeguards are still on
        own_outcome = sender.send(OutboundMessage(own, "to self " + marker, "body"), "status")
        check(not own_outcome.sent and gateway.sent == attempts + 1, "sending to the system's own mailbox is still blocked")
        bounce = sender.send(OutboundMessage(daemon, "reply to bounce " + marker, "body"), "status")
        check(not bounce.sent and gateway.sent == attempts + 1, "replying to mailer-daemon is still blocked")

        blocked = int(factory.scalar("SELECT COUNT(*) FROM outbound_log WHERE subject LIKE @like AND blocked = TRUE AND block_reason IS NOT NULL",
                                     {"like": "%" + marker}))
        check(blocked == 2, f"the 2 blocked attempts are recorded in outbound_log with reasons ({blocked} rows)")
    finally:
        factory.execute("DELETE FROM outbound_log WHERE subject LIKE @like", {"like": "%" + marker})

    print("ALL PASS" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    factory = attr(container, "sql_connection_factory")
    attr(container, "schema_migrator").apply()
    return exit_code(run_checks(factory))

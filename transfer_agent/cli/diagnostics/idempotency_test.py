"""Port of IdempotencyTest.cs. Task 2.3 integration test against the real processed_messages table. Cleans up its own rows. Run with: --idempotency-test"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.cli.diagnostics._common import Checker, attr, exit_code, short_tag


def run_checks(factory: Any, schema: Any) -> bool:
    t = Checker()

    def check(ok: bool, what: str) -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {what}")
        if not ok:
            t.failures += 1

    schema.apply()
    repo = ProcessedMessageRepository(factory)
    run = short_tag()
    mid = f"idemtest-{run}-a@test.invalid"
    stuck_id = f"idemtest-{run}-b@test.invalid"
    long_id = f"idemtest-{run}-" + "x" * 600 + "@test.invalid"
    keys = [ProcessedMessageRepository.key(m) for m in (mid, stuck_id, long_id)]

    try:
        check(not repo.is_known(mid), "a new Message-ID is unknown")
        check(repo.try_claim(mid, "student@test.invalid", "Transcript"), "first claim succeeds")
        check(not repo.try_claim(mid, "student@test.invalid", "Transcript"), "second claim of the same Message-ID is refused (duplicate)")
        check(not repo.try_claim(f"<{mid}>", None, None), "angle brackets do not defeat the check")

        repo.complete(mid, "BU-Transfer/01-Intake", "receipt sent")
        check(not repo.try_claim(mid, None, None), "still refused after the message is completed")

        restarted = ProcessedMessageRepository(factory)  # a fresh instance, as after a worker restart
        check(restarted.is_known(mid), "a restarted worker still knows the message (state is in the database)")
        check(not restarted.try_claim(mid, None, None), "a restarted worker cannot claim it again")

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: repo.try_claim(stuck_id, "s@test.invalid", "Race"), range(8)))
        winners = sum(1 for r in results if r)
        check(winners == 1, f"8 simultaneous claims: exactly one wins (winners: {winners})")

        stuck = repo.get_stuck(timedelta(0))
        check(any(s.message_id == ProcessedMessageRepository.key(stuck_id) for s in stuck), "claimed-but-not-completed message is reported as stuck")
        check(all(s.message_id != ProcessedMessageRepository.key(mid) for s in stuck), "completed message is not reported as stuck")

        check(repo.try_claim(long_id, None, None) and not repo.try_claim(long_id, None, None), "a 600-character Message-ID is handled (hashed key)")
    finally:
        factory.execute("DELETE FROM processed_messages WHERE message_id IN @keys", {"keys": keys})

    print("ALL PASS" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    return exit_code(run_checks(attr(container, "sql_connection_factory"), attr(container, "schema_migrator")))

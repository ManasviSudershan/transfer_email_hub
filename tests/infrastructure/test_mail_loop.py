from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from transfer_agent.data.repositories.processed_message_repository import StuckMessage
from transfer_agent.data.repositories.status_folder_repository import StatusFolder
from transfer_agent.mail.mail_models import MessageRef
from transfer_agent.infrastructure.mail_loop import LoopHealth, MailLoop


class _Status:
    def __init__(self, name):
        self.name = name


class _Gateway:
    def __init__(self, loop_holder, messages, fail_connects=0):
        self.holder = loop_holder
        self.messages = messages
        self.fail_connects = fail_connects
        self.connects = 0
        self.ensured = None
        self.waits = 0

    def connect(self):
        self.connects += 1
        if self.fail_connects > 0:
            self.fail_connects -= 1
            raise OSError("network down")

    def ensure_folders(self, folders):
        self.ensured = list(folders)

    def list_messages(self, folder):
        return list(self.messages)

    def get_message(self, folder, uid):
        return SimpleNamespace(uid=uid)

    def wait_for_new_mail(self, timeout):
        self.waits += 1
        self.holder["loop"].stop()
        return False


class _Processed:
    def __init__(self, known=()):
        self.known = set(known)

    def is_known(self, message_id):
        return message_id in self.known

    def get_stuck(self, older):
        return [StuckMessage("stuck-1", "a@b.c", "subj", None)]


class _Processor:
    def __init__(self, statuses, known=None):
        self.statuses = statuses
        self.processed = []
        self.known = known

    def process(self, m):
        self.processed.append(m.uid)
        if self.known is not None and self.statuses.get(m.uid) == "Processed":
            self.known.add(f"m{m.uid}")
        s = self.statuses.get(m.uid)
        if s == "boom":
            raise RuntimeError("bad message")
        return SimpleNamespace(status=_Status(s), detail="no agent yet")


class _Board:
    def __init__(self, fail=False):
        self.sweeps = 0
        self.fail = fail

    def sweep(self):
        self.sweeps += 1
        if self.fail:
            raise RuntimeError("sweep failed")
        return 0


def _loop(messages, statuses, known=(), fail_connects=0, board_fail=False):
    holder = {}
    gateway = _Gateway(holder, messages, fail_connects)
    processed = _Processed(known)
    processor = _Processor(statuses, processed.known)
    board = _Board(board_fail)
    schema = SimpleNamespace(applied=0, apply=lambda: None)
    health = LoopHealth()
    folders = SimpleNamespace(get_all=lambda: [StatusFolder("intake", "BU-Transfer/01-Intake", None, 1)])
    loop = MailLoop(gateway, processor, processed, folders, board, schema, health)
    loop.RETRY_DELAY = timedelta(milliseconds=10)
    holder["loop"] = loop
    return loop, gateway, processor, board, health


def test_loop_processes_new_mail_sweeps_board_and_updates_health():
    msgs = [MessageRef("INBOX", 1, "m1", "one"), MessageRef("INBOX", 2, "m2", "two"), MessageRef("INBOX", 3, "m3", "known"),
            MessageRef("INBOX", 4, "m4", "left in inbox")]
    loop, gateway, processor, board, health = _loop(msgs, {1: "Processed", 2: "boom", 4: "NotBuiltYet"}, known={"m3"})
    loop.start()
    loop.join(5)
    assert not loop.is_alive()
    assert processor.processed == [1, 2, 4, 2]   # 2 failed (marked stuck, retried next pass); 1 is known after success; 4 is left in the INBOX once
    assert gateway.ensured == ["BU-Transfer/01-Intake"]
    assert board.sweeps >= 1 and gateway.waits == 1
    assert health.mail_loop_enabled is True and health.passes == 1 and health.last_error is None and health.last_pass_at is not None
    # the NotBuiltYet message is not downloaded again in the second pass of the same wait cycle
    assert processor.processed.count(4) == 1


def test_start_failure_is_retried_until_it_works():
    loop, gateway, processor, board, health = _loop([], {}, fail_connects=2)
    loop.start()
    loop.join(5)
    assert not loop.is_alive()
    assert gateway.connects >= 3 and health.passes == 1


def test_failed_board_sweep_does_not_stop_the_pass():
    loop, gateway, processor, board, health = _loop([], {}, board_fail=True)
    loop.start()
    loop.join(5)
    assert health.passes == 1 and health.last_error is None


def test_pass_failure_sets_last_error_and_stop_ends_the_retry_wait():
    loop, gateway, processor, board, health = _loop([], {})
    loop.RETRY_DELAY = timedelta(seconds=30)

    def failing_list(folder):
        raise ConnectionError("dropped")
    gateway.list_messages = failing_list
    loop.start()
    for _ in range(200):
        if health.last_error:
            break
        loop.join(0.01)
    assert health.last_error == "ConnectionError"
    loop.stop(join_timeout=5)
    assert not loop.is_alive()

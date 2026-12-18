"""Port of MailSelfTest.cs. Task 2.1 integration test: the intake mailbox sends itself a message and the gateway reads, inspects and moves it.
Leaves one message in the BU-Transfer/zz-selftest label per run; delete that label in Gmail when finished. Run with: --mail-selftest"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from transfer_agent.mail.mail_models import MailAttachment, OutboundMessage
from transfer_agent.cli.diagnostics._common import Checker, attr, exit_code, short_tag

TEST_FOLDER = "BU-Transfer/zz-selftest"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_checks(mail: Any, self_address: str) -> bool:
    t = Checker()

    def check(ok: bool, what: str, detail: str | None = None) -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {what}{'' if detail is None else f' ({detail})'}")
        if not ok:
            t.failures += 1

    mail.connect()
    check(True, "connect (IMAP login)")

    mail.ensure_folders([TEST_FOLDER])
    folders = mail.list_folders()
    check(any(f.lower() == TEST_FOLDER.lower() for f in folders), "EnsureFolders created a nested folder", TEST_FOLDER)
    mail.ensure_folders([TEST_FOLDER])
    folders = mail.list_folders()
    check(sum(1 for f in folders if f.lower() == TEST_FOLDER.lower()) == 1, "EnsureFolders is idempotent")

    tag = short_tag()
    subject = f"[selftest {tag}] gateway round trip"
    payload = f"selftest-payload-{tag}"
    # Start waiting first (IMAP connection), then send over SMTP (separate connection), so delivery cannot beat the wait.
    started = _now()
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(mail.wait_for_new_mail, timedelta(seconds=60))
        time.sleep(2)
        send_start = _now()
        sent_id = mail.send(OutboundMessage(self_address, subject, "Plain text body.", "<p>HTML body.</p>",
                                            attachments=[MailAttachment("hello.txt", "text/plain", payload.encode("utf-8"))]))
        send_seconds = (_now() - send_start).total_seconds()
        check(bool(sent_id and sent_id.strip()), "SendAsync (SMTP) returned a Message-ID", f"{send_seconds:0.1f}s")

        woke = waiting.result()
    check(bool(woke), "WaitForNewMail (IDLE) woke when the message arrived",
          f"{(_now() - started).total_seconds():0.1f}s after start, {(_now() - send_start).total_seconds() - send_seconds:0.1f}s after send finished")

    got = None
    deadline = _now() + timedelta(seconds=90)
    while got is None and _now() < deadline:
        found = next((m for m in mail.list_messages("INBOX") if m.subject == subject), None)
        if found is not None:
            got = mail.get_message("INBOX", found.uid)
        if got is None:
            mail.wait_for_new_mail(timedelta(seconds=10))
    check(got is not None, "message arrived and ListMessages + GetMessage found it")
    if got is None:
        return False

    check(got.from_address.lower() == self_address.lower(), "From parsed", got.from_address)
    check("Plain text body." in got.text_body, "text body parsed")
    check(got.html_body is not None and "HTML body." in got.html_body, "HTML body parsed")
    check(len(got.attachments) == 1 and got.attachments[0].file_name == "hello.txt" and got.attachments[0].content.decode("utf-8") == payload,
          "attachment name and bytes intact")
    auto = got.headers.get("Auto-Submitted") if "Auto-Submitted" in got.headers else None
    check(auto == "auto-generated", "Auto-Submitted header present")
    print(f"INFO  Message-ID sent={sent_id} received={got.message_id} (same: {sent_id == got.message_id})")
    ar = got.headers.get("Authentication-Results") if "Authentication-Results" in got.headers else None
    print(f"INFO  Authentication-Results: {ar[:120] if ar is not None else '(none: normal for mail sent to itself)'}")

    mail.move("INBOX", got.uid, TEST_FOLDER)
    still_there = any(m.subject == subject for m in mail.list_messages("INBOX"))
    check(not still_there, "MoveAsync removed it from INBOX")
    check(mail.count_messages(TEST_FOLDER) >= 1, "message is in the destination folder")

    print("ALL PASSED" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    mail = attr(container, "mail_gateway", "imap_mail_gateway")
    options = attr(container, "mail_options")
    return exit_code(run_checks(mail, options.user))

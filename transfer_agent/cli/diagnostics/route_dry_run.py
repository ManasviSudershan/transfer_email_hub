"""Port of RouteDryRun.cs. Prints the routing decision for every message in the INBOX. Read-only: nothing is claimed, moved, sent or marked.
Run with: --route-dry-run"""
from __future__ import annotations

from typing import Any

from transfer_agent.domain.routing import router
from transfer_agent.cli.diagnostics._common import attr


def run_checks(mail: Any, builder: Any, folders: Any, schema: Any) -> None:
    schema.apply()
    folder_map = {f.status_key: f.folder_path for f in folders.get_all()}
    mail.connect()

    refs = mail.list_messages("INBOX")
    print(f"INBOX has {len(refs)} message(s). Dry run: nothing will be moved.")
    for r in refs:
        m = mail.get_message("INBOX", r.uid)
        d = router.route_inbound(builder.build(m))
        if d.status_key is None:
            target = "(stay)"
        else:
            target = folder_map.get(d.status_key, f"?? {d.status_key} not in status_folders")
        print()
        print(f"From: {m.from_address}   Subject: {m.subject}")
        print(f"  -> {d.rule}  {target}  [{getattr(d.action, 'name', d.action)}]  {d.reason}")


def run(container: Any, args: list[str]) -> int:
    run_checks(attr(container, "mail_gateway", "imap_mail_gateway"), attr(container, "facts_builder"), attr(container, "status_folder_repository"),
               attr(container, "schema_migrator"))
    return 0

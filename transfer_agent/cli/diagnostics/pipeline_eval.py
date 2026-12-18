"""Port of PipelineEval.cs. Task 3.12 end to end, with the REAL model and the real database: Jordan Lee emails the two Case A transcript PDFs; the intake opens
a case, sends the receipt, reads and checks both documents, saves the six courses and runs the rules on each. Only the mailbox is a recording stand-in.
Cleans up its rows and restores the case counter; the formats it learns are removed again unless they were already remembered. Run with: --pipeline-test"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from transfer_agent.mail.mail_models import InboundMessage, MailAttachment
from transfer_agent.cli.diagnostics import _wiring
from transfer_agent.cli.diagnostics._common import Checker, attr, exit_code, fixed, ljust, norm_words, require_repo_root, rjust, up_to_two
from transfer_agent.cli.diagnostics._standins import NoModelMatcher, RecordingGateway

OWN = "bu.transfer.intake@gmail.com"
GMAIL_PASS = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass header.from=gmail.com"


def _one(items, what: str = "element"):
    items = list(items)
    if len(items) != 1:
        raise RuntimeError(f"Sequence contains {'no' if not items else 'more than one'} matching {what}")
    return items[0]


def run_checks(factory: Any, schema: Any, analyzer: Any, format_repo: Any, transcripts_dir: str | Path) -> bool:
    t = Checker()
    check = t.check
    conn = factory
    directory = Path(transcripts_dir)

    schema.apply()
    # A temporary student named like the transcripts, so the real roster (whose names and mailboxes change) is not involved.
    jordan = f"pipeline-{uuid.uuid4().hex}@test.invalid"
    conn.execute("DELETE FROM students WHERE bu_id = 'UTEST201'")
    conn.execute("INSERT INTO students (bu_id, name, email, program, start_term) VALUES ('UTEST201', 'Jordan A. Lee', @jordan, 'Computer Science', 'Fall 2026')", {"jordan": jordan})
    year = datetime.now(timezone.utc).year
    counter_before = conn.scalar("SELECT last_number FROM case_counters WHERE year = @year", {"year": year})
    schools = ["Lakeshore Community College", "Harbor College"]
    known_formats_before = {f.format_id for f in format_repo.get_all()}
    from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
    EquivalencyRepository(factory, format_repo).seed_demo()   # the three approved decisions behind A1 to A3 (task 1.7)
    reuse_before = [(r["id"], r["times"]) for r in conn.query("SELECT equivalency_id AS id, times_reused AS times FROM equivalency_official")]

    key = f"pipelinetest-{uuid.uuid4().hex[:8]}"
    storage = os.path.join(tempfile.gettempdir(), f"bu-pipeline-test-{key}", "storage")
    gateway = RecordingGateway()
    w = _wiring.build(factory, gateway, analyzer=analyzer, matcher=NoModelMatcher(), interpreter=None, storage_root=storage,
                      decision_key="pipeline-test-key-0123456789abcdef", mail_user=OWN)
    courses, cases = w.courses, w.cases

    def norm(s: Any) -> str:
        return norm_words(s)

    try:
        files = ["Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Harbor_College_Transcript_Jordan_Lee.pdf"]
        attachments = [MailAttachment(f, "application/pdf", (directory / f).read_bytes()) for f in files]
        message = InboundMessage("INBOX", 1, f"{key}@test.invalid", None, [], jordan, None, [OWN], "My transfer transcripts",
                                 datetime(2026, 10, 29, 9, 30, 0, tzinfo=timezone.utc), "Hello", None, {"Authentication-Results": GMAIL_PASS}, attachments)

        print("-- Jordan Lee emails both real transcript PDFs")
        result = w.processor.process(message)
        case_id = result.case_id
        print(f"   {result.detail}")
        check(result.status.name == "Processed" and case_id is not None, "the submission is accepted and a case is opened", case_id)
        if case_id is None:
            return False

        the_case = cases.find(case_id)
        check(the_case.status == "AWAITING_SYLLABUS", "both documents were verified, the lookup ran and a syllabus was requested: the case is AWAITING_SYLLABUS", the_case.status)
        check(len(gateway.sent) == 2 and all(m.subject.startswith(f"[{case_id}]") for m in gateway.sent),
              "two emails were sent, both in the case thread: the receipt and the syllabus request (no notice: nothing was wrong)", f"{len(gateway.sent)} email(s)")
        check(gateway.moves[-1][2] == "BU-Transfer/03-Awaiting-Syllabus", "the original email is filed in 03-Awaiting-Syllabus")
        check(int(conn.scalar("SELECT COUNT(*) FROM documents WHERE case_id = @caseId AND content_status = 'verified'", {"caseId": case_id})) == 2, "both documents are recorded as verified")

        print("-- the six courses and what the rules decided")
        saved = courses.get_by_case(case_id)
        for c in saved:
            bu = fixed(c.credits_bu, 2) if c.credits_bu is not None else "-"
            print(f"   {ljust(c.code, 10)} {ljust(c.calendar, 9)} {rjust(up_to_two(c.credits_raw) if c.credits_raw is not None else '', 5)} cr  {ljust(c.grade, 3)} {ljust(c.term, 24)} "
                  f"-> {ljust(c.rule_outcome, 12)} BU credits {bu}")
        check(len(saved) == 6, "six course rows are saved", str(len(saved)))

        key_json = json.loads((directory / "Case_A_expected.json").read_text(encoding="utf-8"))
        expected = [(c["code"], Decimal(str(c["credits"])), c["grade"]) for s in key_json for term in s["terms"] for c in term["courses"]]
        check(all(any(norm(c.code) == norm(code) and c.credits_raw == credits and norm(c.grade) == norm(grade) for c in saved) for code, credits, grade in expected),
              "every course matches the answer key (code, credits as printed, grade)")
        check(all(c.rule_outcome == "eligible" and not c.evaluator_confirms and c.parse_flags_json is None for c in saved), "all six are eligible, with nothing flagged")

        semester = [c for c in saved if c.calendar == "semester"]
        quarter = [c for c in saved if c.calendar == "quarter"]
        check(len(semester) == 5 and all(c.credits_bu == Decimal(4) for c in semester), "the five Lakeshore courses are semester credits and keep 4.00 BU credits")
        check(len(quarter) == 1 and quarter[0].credits_raw == Decimal(4) and quarter[0].credits_bu == Decimal("2.66"),
              "Harbor CS 12 is a quarter course: 4 quarter credits as printed, 2.66 BU credits (case A6)",
              f"{quarter[0].credits_raw} -> {quarter[0].credits_bu}" if len(quarter) == 1 else f"{len(quarter)} quarter courses")
        check(len(quarter) == 1 and "two-thirds of a semester credit" in quarter[0].rule_reasons_json, "the stored reason explains the conversion in plain English")
        check(all("Hub units" in c.rule_notes_json for c in saved), "every course carries the Hub note")
        check(all(c.institution_id is not None and c.format_id is not None for c in saved), "each course is linked to its school and to the remembered transcript format")

        print("-- the equivalency lookup (task 4.1): what BU already approved")
        matches = courses.get_for_matching(case_id)
        for m in matches:
            print(f"   {ljust(m.code, 10)} -> {ljust(m.status, 8)} {'' if m.bu_course is None else '= ' + m.bu_course + ' '}({m.match_source})")

        def row(code: str):
            return _one((r for r in matches if norm(r.code) == norm(code)))

        check(row("MATH 151").status == "MATCHED" and row("MATH 151").bu_course == "CAS MA 123", "A1 Lakeshore MATH 151 is MATCHED to CAS MA 123, applied automatically")
        check(row("ECON 201").status == "MATCHED" and row("ECON 201").bu_course == "CAS EC 101", "A2 Lakeshore ECON 201 is MATCHED to CAS EC 101")
        check(row("PSYC 101").status == "MATCHED" and row("PSYC 101").bu_course == "CAS PS 101", "A3 Lakeshore PSYC 101 is MATCHED to CAS PS 101")
        check(row("CIS 210").status == "AWAITING_SYLLABUS" and row("BIOL 220").status == "AWAITING_SYLLABUS" and row("CS 12").status == "AWAITING_SYLLABUS"
              and all(m.status != "AWAITING_SYLLABUS" or m.match_source == "none" for m in matches),
              "A4 CIS 210, A5 BIOL 220 and A6 Harbor CS 12 were Maybes (no earlier decision) and are now AWAITING_SYLLABUS")
        check(cases.find(case_id).status == "AWAITING_SYLLABUS", "with three Maybes left, the case is AWAITING_SYLLABUS")

        print("-- the syllabus request (task 4.2): the email Jordan receives")
        request = _one(m for m in gateway.sent if "we need the syllabus" in m.text_body)
        print(request.text_body)
        print("-----------------------------------------------------------")
        needed = request.text_body[request.text_body.index("For the courses below"):]
        check("CIS 210" in needed and "BIOL 220" in needed and "CS 12" in needed and "Lakeshore Community College" in needed and "Harbor College" in needed,
              "the request names exactly CIS 210, BIOL 220 and Harbor CS 12, grouped by school")
        check("MATH 151" not in needed and "ECON 201" not in needed and "PSYC 101" not in needed and "3 of your courses are already covered" in request.text_body,
              "the three approved courses are not asked for: they are listed as already covered")
        check("Harbor College is new to us" in request.text_body and "Lakeshore Community College is new to us" not in request.text_body,
              "Harbor College is flagged as new to us (a catalogue link is welcome); Lakeshore, a known school, is not")
        states = {r.code: r.status for r in courses.get_for_matching(case_id)}
        check(sum(1 for v in states.values() if v == "AWAITING_SYLLABUS") == 3 and sum(1 for v in states.values() if v == "MATCHED") == 3, "three courses are AWAITING_SYLLABUS, three are MATCHED")
        check(int(conn.scalar("SELECT COUNT(*) FROM syllabus_requests WHERE case_id = @caseId AND status = 'requested'", {"caseId": case_id})) == 3,
              "three syllabus requests are logged, ready for the reply (4.3) and the reminders (4.4)")
        check(int(conn.scalar("SELECT COUNT(*) FROM reuse_log WHERE case_id = @caseId AND step = 'exact' AND saved_llm_call = TRUE", {"caseId": case_id})) == 3,
              "three reuses are logged: three decisions applied without an AI matcher call or an evaluator email")
        check(all(m.program_flags_json is None for m in matches if m.status == "MATCHED"), "no program rule flags the three matched courses (Computer Science student)")
    finally:
        created = [r["case_id"] for r in conn.query("SELECT case_id FROM cases WHERE student_message_id LIKE @like", {"like": key + "%"})]
        ids = {"ids": created or ["none"]}
        conn.execute("DELETE FROM course_matches WHERE case_id IN @ids", ids)
        conn.execute("DELETE FROM syllabus_requests WHERE case_id IN @ids", ids)
        conn.execute("DELETE FROM reuse_log WHERE case_id IN @ids", ids)
        for eq_id, times in reuse_before:
            conn.execute("UPDATE equivalency_official SET times_reused = @times WHERE equivalency_id = @id", {"id": eq_id, "times": times})
        conn.execute("DELETE FROM courses WHERE case_id IN @ids", ids)
        conn.execute("DELETE FROM documents WHERE message_id LIKE @like OR case_id IN @ids", {"like": key + "%", **ids})
        conn.execute("DELETE FROM processed_messages WHERE message_id LIKE @like", {"like": key + "%"})
        conn.execute("DELETE FROM outbound_log WHERE case_id IN @ids", ids)
        conn.execute("DELETE FROM cases WHERE case_id IN @ids", ids)
        conn.execute("DELETE FROM students WHERE bu_id = 'UTEST201'")
        if counter_before is None:
            conn.execute("DELETE FROM case_counters WHERE year = @year", {"year": year})
        else:
            conn.execute("UPDATE case_counters SET last_number = @n WHERE year = @year", {"n": counter_before, "year": year})
        # formats learned by this run are forgotten again; formats that already existed are kept
        wanted = {s.lower() for s in schools}
        learned = sorted({f.institution_name for f in format_repo.get_all() if f.format_id not in known_formats_before and (f.institution_name or "").lower() in wanted})
        if learned:
            format_repo.delete_for_institutions(learned)
        shutil.rmtree(os.path.dirname(storage), ignore_errors=True)

    print("ALL PASS" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    root = require_repo_root()
    if root is None:
        return 0
    return exit_code(run_checks(attr(container, "sql_connection_factory"), attr(container, "schema_migrator"), attr(container, "document_analyzer", "live_document_analyzer"),
                                attr(container, "format_repository"), root / "data" / "synthetic" / "transcripts"))

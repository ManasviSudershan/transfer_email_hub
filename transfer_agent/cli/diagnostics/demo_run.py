"""Port of DemoRun.cs. Tasks 8.3 and 8.7: the whole Case A story, then Case A2 (a second student with the same courses), with the REAL model and the real database.
Only the mailbox is a recording stand-in (main.py swaps it in for `--demo`) and the people are scripted: the student replies with her syllabi, the BU faculty decide
(CIS 210 equals CAS CS 112, the other two earn elective credit), Credit Evaluation staff post and answer POSTED. Human waiting time is therefore zero here; what is
measured is the system's own time, the number of emails, the model tokens and cost, and how much of Case A2 is answered without the model. Everything it creates is
removed again. Writes docs/reports/Demo_Run_Report.md. Run with: --demo"""
from __future__ import annotations

import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from transfer_agent.mail.mail_models import InboundMessage, MailAttachment
from transfer_agent.application.metrics_report import MetricsReport
from transfer_agent.cli.diagnostics._common import Checker, attr, find_repo_root, fixed
from transfer_agent.cli.diagnostics._standins import RecordingGateway

OWN = "bu.transfer.intake@gmail.com"
GMAIL_PASS = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass header.from=gmail.com"


@dataclass
class Timed:
    name: str
    seconds: float
    emails: list[str]


def _short(s: str) -> str:
    return s if len(s) <= 96 else s[:93] + "..."


def run(container: Any, args: list[str]) -> int:
    gw = attr(container, "imap_mail_gateway", "mail_gateway")
    if not isinstance(gw, RecordingGateway):
        print("--demo needs the recording mailbox stand-in (main.py registers it for this flag).")
        return 1
    root = find_repo_root()
    if root is None:
        print("Run this from inside the repository (pyproject.toml not found).")
        return 0
    return run_demo(container, gw, str(root))


def run_demo(container: Any, gw: RecordingGateway, repo_root: str) -> int:
    factory = attr(container, "sql_connection_factory")
    processor = attr(container, "message_processor")
    posting = attr(container, "posting_stage")
    attr(container, "schema_migrator").apply()
    conn = factory

    tag = uuid.uuid4().hex[:8]

    def addr(who: str) -> str:
        return f"demo-{tag}-{who}@test.invalid"

    jordan_a, jordan_b, eval_cs, eval_bio, staff = addr("a"), addr("a2"), addr("eval-cs"), addr("eval-bio"), addr("staff")

    t = Checker()
    check = t.check

    year = datetime.now(timezone.utc).year
    counter_before = conn.scalar("SELECT last_number FROM case_counters WHERE year = @year", {"year": year})
    active_before = [r["id"] for r in conn.query("SELECT id FROM evaluators WHERE department IN ('Computer Science', 'Biology') AND active = TRUE")]
    staff_before = conn.scalar("SELECT value FROM rule_settings WHERE setting_key = 'staff.posting_email'") or ""
    case_ids: list[str] = []
    timeline: list[Timed] = []
    started = time.perf_counter()

    try:
        attr(container, "equivalency_repository").seed_demo()
        conn.execute("DELETE FROM students WHERE bu_id LIKE 'UDEMO%'")
        conn.execute("INSERT INTO students (bu_id, name, email, program, start_term) VALUES ('UDEMO1', 'Jordan A. Lee', @a, 'Computer Science', 'Fall 2026'), "
                     "('UDEMO2', 'Jordan A. Lee', @b, 'Computer Science', 'Fall 2026')", {"a": jordan_a, "b": jordan_b})
        conn.execute("UPDATE evaluators SET active = FALSE WHERE department IN ('Computer Science', 'Biology')")
        conn.execute("INSERT INTO evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Demo Computing', @e), ('Biology', 'Dr. Demo Biology', @b)", {"e": eval_cs, "b": eval_bio})
        conn.execute("UPDATE rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", {"v": staff})

        def read(folder: str, file: str) -> bytes:
            return (Path(repo_root) / "data" / "synthetic" / folder / file).read_bytes()

        lakeshore = ("Lakeshore_CC_Transcript_Jordan_Lee.pdf", read("transcripts", "Lakeshore_CC_Transcript_Jordan_Lee.pdf"))
        harbor = ("Harbor_College_Transcript_Jordan_Lee.pdf", read("transcripts", "Harbor_College_Transcript_Jordan_Lee.pdf"))
        cis = ("CIS 210.pdf", read("student_syllabi", "CIS 210.pdf"))
        bio = ("BIOL 220.pdf", read("student_syllabi", "BIOL 220.pdf"))
        cs12 = ("CS 12.pdf", read("student_syllabi", "CS 12.pdf"))

        uid = {"n": 5000}

        def inbound(frm: str, subject: str, body: str, *files: tuple[str, bytes]) -> InboundMessage:
            uid["n"] += 1
            return InboundMessage("INBOX", uid["n"], f"demo-{tag}-{uid['n']}@test.invalid", None, [], frm, None, [OWN], subject, datetime.now(timezone.utc), body, None,
                                  {"Authentication-Results": GMAIL_PASS}, [MailAttachment(n, "application/pdf", b) for n, b in files])

        def who(to: str) -> str:
            return {jordan_a: "student A", jordan_b: "student A2", eval_cs: "evaluator CS", eval_bio: "evaluator Bio", staff: "staff"}.get(to, to)

        def thread(case_id: str) -> str:
            return f"[{case_id}] Transfer credit evaluation"

        def step(name: str, m: InboundMessage):
            before = len(gw.sent)
            t0 = time.perf_counter()
            result = processor.process(m)
            elapsed = time.perf_counter() - t0
            emails = [f"{who(e.to)}: {_short(e.subject)}" for e in gw.sent[before:]]
            timeline.append(Timed(name, elapsed, emails))
            print(f"-- {name}  ({elapsed:0.1f} s)")
            for e in emails:
                print(f"     email  {e}")
            return result

        # Evaluators decide every packet that has been sent and not answered yet. Faculty judgement is scripted: CIS 210 is CAS CS 112, anything else is elective credit.
        answered: set[str] = set()

        def decide_all(case_id: str) -> None:
            for mail in [e for e in gw.sent if e.to in (eval_cs, eval_bio) and e.subject.startswith(f"[{case_id}][DEC-")]:
                if mail.subject in answered:
                    continue
                answered.add(mail.subject)
                lines = [f"C{m.group(1)}: {'APPROVE CAS CS 112' if m.group(2) == 'CIS 210' else 'ELECTIVE'}"
                         for m in re.finditer(r"^C(\d+): (CIS 210|BIOL 220|CS 12) ", mail.text_body, re.MULTILINE)]
                who_ = "the Computer Science evaluator" if mail.to == eval_cs else "the Biology evaluator"
                step(f"   {who_} answers {', '.join(l[:2] for l in lines)}", inbound(mail.to, "Re: " + mail.subject, "\n".join(lines)))
                step(f"   {who_} confirms", inbound(mail.to, "Re: " + mail.subject, "CONFIRM"))

        def run_case(label: str, student: str, expect_reuse: bool) -> str:
            first = step(f"{label}: the student emails her transcripts", inbound(student, "My transfer transcripts", "Hi, please find my transcripts. Thanks, Jordan", lakeshore, harbor))
            case_id = first.case_id
            case_ids.append(case_id)
            request = [e for e in gw.sent if e.to == student and "we need the syllabus" in e.text_body][-1]
            # only the part of the request that asks for syllabi (the courses BU already covers are listed above it)
            asked = request.text_body[request.text_body.index("we need the syllabus"):]
            needs_bio = "BIOL 220" in asked
            needs_cis = "CIS 210" in asked
            check(any(e.to == student and e.subject == thread(case_id) and "Case ID" in e.text_body for e in gw.sent), f"{label}: the student gets a receipt with the case ID")
            check("CS 12" in asked and "already covered" in request.text_body and "MATH 151" in request.text_body and needs_bio and (needs_cis != expect_reuse),
                  f"{label}: CIS 210 is already decided by BU, so only BIOL 220 and CS 12 are asked for" if expect_reuse
                  else f"{label}: the request lists CIS 210, BIOL 220 and CS 12 and names the three courses BU already covers")

            files = ([cis] if needs_cis else []) + [bio, cs12]
            step(f"{label}: the student sends the syllabi", inbound(student, f"Re: {thread(case_id)}", "Here are the syllabi.", *files))
            decide_all(case_id)
            status = conn.scalar("SELECT status FROM cases WHERE case_id = @caseId", {"caseId": case_id})
            check(status == "READY_TO_POST", f"{label}: all decisions are confirmed, the case is READY_TO_POST", status)

            lst = posting.run(force=True, preview=False, only_cases=[case_id])
            timeline.append(Timed(f"{label}: the posting-ready list goes to staff", 0, [lst.summary]))
            print(f"-- {label}: the posting-ready list goes to staff\n     {lst.summary}")
            step(f"{label}: staff post the credit and reply POSTED", inbound(staff, "Re: Posting-ready transfer credit", f"POSTED {case_id}"))
            status = conn.scalar("SELECT status FROM cases WHERE case_id = @caseId", {"caseId": case_id})
            check(status == "CLOSED" and any(e.to == student and "is complete" in e.text_body for e in gw.sent), f"{label}: the case is CLOSED and the student has the closing email", status)
            return case_id

        print("==== Case A: Jordan, Lakeshore + Harbor transcripts, six courses ====")
        case_a = run_case("A ", jordan_a, expect_reuse=False)
        elapsed_a = time.perf_counter() - started
        print()
        print("==== Case A2: a second student with the same courses ====")
        case_b = run_case("A2", jordan_b, expect_reuse=True)
        elapsed_all = time.perf_counter() - started

        # ---- numbers
        report = attr(container, "metrics_report")
        m_a = report.build([case_a])
        m_b = report.build([case_b])
        m_all = report.build([case_a, case_b])
        check(elapsed_a < 360, f"Case A runs in under 6 minutes ({elapsed_a:0.0f} s of system time, people scripted)", f"{elapsed_a:0.0f} s")
        check(elapsed_all < 360, "the whole demo (A and A2) runs in under 6 minutes", f"{elapsed_all:0.0f} s")
        check(m_b.total_usd < m_a.total_usd, "Case A2 costs less model usage than Case A", f"A {fixed(m_a.total_usd, 4)} USD, A2 {fixed(m_b.total_usd, 4)} USD")
        check(m_b.reuse_exact > m_a.reuse_exact and m_b.match_cache >= 1, "Case A2 reuses BU's earlier decision and the stored matcher answer",
              f"reuse A {m_a.reuse_exact} -> A2 {m_b.reuse_exact}; cache hits {m_b.match_cache}")
        check(not any(not e.to.endswith(".invalid") for e in gw.sent), "every email went to a made-up address (no real person is ever contacted)")
        check(any(a.agent == "parse" for a in m_all.agents) and any(a.agent == "match" for a in m_all.agents), "the model usage of both agents is recorded per case",
              ", ".join(f"{a.agent} {a.calls}" for a in m_all.agents))

        sb: list[str] = []
        sb.append("# Demo run: Case A and Case A2\n")
        sb.append(f"Run on {datetime.now():%Y-%m-%d %H:%M} with the real gpt-4o model and the real database; the mailbox is a recording stand-in and the people are scripted "
                  "(the student replies at once, the BU faculty decide at once, staff post at once). **Human waiting time is therefore zero here**; what is measured is the system's own work.\n")
        sb.append(f"Total wall-clock time: **{elapsed_all:0.0f} s** (Case A {elapsed_a:0.0f} s, Case A2 {elapsed_all - elapsed_a:0.0f} s). Emails sent: {len(gw.sent)}.\n")
        sb.append("## Timeline\n")
        sb.append("| Step | Seconds | Emails sent in this step |")
        sb.append("|---|---|---|")
        for tm in timeline:
            sb.append(f"| {tm.name.strip()} | {tm.seconds:0.1f} | {'-' if not tm.emails else '<br>'.join(tm.emails)} |")
        sb.append("")
        sb.append("## Case A versus Case A2\n")
        sb.append("| | Case A (first student) | Case A2 (same courses) |")
        sb.append("|---|---|---|")
        sb.append(f"| Courses resolved by an earlier BU decision (no model, no evaluator) | {m_a.reuse_exact} of {m_a.courses} | {m_b.reuse_exact} of {m_b.courses} |")
        sb.append(f"| Syllabi asked for | {m_a.flagged} | {m_b.flagged} |")
        sb.append(f"| Matcher answers from the model / from the cache | {m_a.match_ai} / {m_a.match_cache} | {m_b.match_ai} / {m_b.match_cache} |")
        sb.append(f"| Model calls (parse + match) | {sum(a.calls for a in m_a.agents)} | {sum(a.calls for a in m_b.agents)} |")
        sb.append(f"| Tokens (input + output) | {sum(a.input_tokens + a.output_tokens for a in m_a.agents)} | {sum(a.input_tokens + a.output_tokens for a in m_b.agents)} |")
        sb.append(f"| Model cost at list price{'' if m_all.prices_confirmed else ' (UNVERIFIED prices)'} | {fixed(m_a.total_usd, 4)} USD | {fixed(m_b.total_usd, 4)} USD |")
        sb.append("")
        sb.append("Notes: transcript parsing is not cached yet (a second student's transcript is a different file), so parsing costs the same in both cases; the savings are in "
                  "matching and evaluator work. An elective decision is specific to one student and is not reused; an approval is.\n")
        sb.append(MetricsReport.render(m_a, "Measured metrics, Case A") + "\n")
        sb.append(MetricsReport.render(m_b, "Measured metrics, Case A2") + "\n")
        out = Path(repo_root) / "docs" / "reports" / "Demo_Run_Report.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(sb), encoding="utf-8")
        print()
        print(MetricsReport.render(m_a, "Case A"))
        print(MetricsReport.render(m_b, "Case A2"))
        print(f"Report written to {out}")
    finally:
        _clean_up(container, conn, case_ids, counter_before, year, active_before, staff_before)

    print()
    print("ALL PASS (everything the demo created was removed again)" if t.failures == 0 else f"{t.failures} CHECK(S) FAILED")
    return 0 if t.failures == 0 else 1


def _clean_up(container: Any, conn: Any, case_ids: list[str], counter_before: Any, year: int, active_before: list[int], staff_before: str) -> None:
    ids = {"ids": case_ids or ["none"]}
    for sql in ("DELETE FROM llm_usage WHERE case_id IN @ids", "DELETE FROM posting_items WHERE case_id IN @ids", "DELETE FROM status_notifications WHERE case_id IN @ids",
                "DELETE FROM info_answers WHERE case_id IN @ids",
                "DELETE FROM evaluator_decisions WHERE packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id IN @ids)",
                "DELETE FROM packet_items WHERE packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id IN @ids)",
                "DELETE FROM evaluator_packets WHERE case_id IN @ids",
                "DELETE FROM course_matches WHERE case_id IN @ids", "DELETE FROM reuse_log WHERE case_id IN @ids", "DELETE FROM syllabus_requests WHERE case_id IN @ids",
                "DELETE FROM courses WHERE case_id IN @ids", "DELETE FROM documents WHERE case_id IN @ids", "DELETE FROM outbound_log WHERE case_id IN @ids",
                "DELETE FROM processed_messages WHERE case_id IN @ids OR message_id LIKE 'demo-%'", "DELETE FROM cases WHERE case_id IN @ids"):
        conn.execute(sql, ids)
    conn.execute("DELETE FROM posting_batches WHERE recipient LIKE 'demo-%'")
    conn.execute("DELETE FROM equivalency_official WHERE approved_by LIKE 'demo-%'")
    conn.execute("DELETE FROM evaluators WHERE email LIKE 'demo-%'")
    if active_before:
        conn.execute("UPDATE evaluators SET active = TRUE WHERE id IN @ids", {"ids": active_before})
    conn.execute("UPDATE rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", {"v": staff_before})
    conn.execute("DELETE FROM students WHERE bu_id LIKE 'UDEMO%'")
    conn.execute("DELETE FROM match_cache")
    if counter_before is None:
        conn.execute("DELETE FROM case_counters WHERE year = @year", {"year": year})
    else:
        conn.execute("UPDATE case_counters SET last_number = @n WHERE year = @year", {"n": counter_before, "year": year})

    # the stored files of the demo cases
    storage_root = os.path.abspath(os.path.join(str(attr(container, "repo_root")), attr(container, "storage_options").root))
    for case_id in case_ids:
        d = os.path.abspath(os.path.join(storage_root, "cases", case_id))
        if os.path.isdir(d) and d.startswith(storage_root):
            shutil.rmtree(d, ignore_errors=True)

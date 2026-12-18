"""Port of IntakeTest.cs. Tasks 2.6 and 2.7 integration test (and everything built on them up to the posting list): MessageProcessor against the real database
tables and a real temporary storage folder, with a recording stand-in for the mailbox so nothing is sent. Cleans up its rows and files and restores the case
counter, so the first real case is still BU-TC-<year>-0001. Run with: --intake-test

The scenarios are in three parts: this module (setup, A to W), _intake_lookup (X to SC: equivalency lookup, syllabus requests, reminders) and
_intake_evaluator (MA to the end: matching, packets, decisions, status updates, posting, closing). The stand-ins live in _standins and are re-exported here
(RecordingGateway is what `--demo` swaps in for the mailbox)."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable, Sequence

from transfer_agent.domain.files import file_hash
from transfer_agent.mail.mail_models import InboundMessage, MailAttachment, OutboundMessage
from transfer_agent.cli.diagnostics import _wiring
from transfer_agent.cli.diagnostics._common import Checker, attr, exit_code, short_tag
from transfer_agent.cli.diagnostics._standins import (CannedInterpreter, CannedMatcher, FakeAnalyzer, LateDispatcher, NoModelMatcher,  # noqa: F401  (re-exported)
                                                   RecordingGateway, mc_wrong_case, quote)

OWN = "bu.transfer.intake@gmail.com"
GMAIL_PASS = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass header.from=gmail.com"


def ids(values: Iterable[str]) -> list[str]:
    v = list(values)
    return v or ["none"]


class Submission:
    def __init__(self, result: Any, issues: OutboundMessage | None, status: str) -> None:
        self.result, self.issues, self.status = result, issues, status


def build_context(factory: Any, schema: Any, t: Checker) -> SimpleNamespace:
    """Everything the three parts share: the wired services around the recording mailbox and the small helpers of the scenarios."""
    schema.apply()
    c = SimpleNamespace(factory=factory, conn=factory, check=t.check, t=t, own=OWN)
    c.year = datetime.now(timezone.utc).year
    c.counter_before = factory.scalar("SELECT last_number FROM case_counters WHERE year = @year", {"year": c.year})
    c.tag = short_tag()
    c.key = key = f"intaketest-{c.tag}"

    # The four people of these scenarios are temporary students with throwaway addresses (removed at the end), so the test never depends on, or
    # adds to, the real mailboxes in the roster and the 6-emails-per-hour limit cannot be used up by real mail.
    c.jordan, c.sam, c.priya, c.alex = (f"{key}-{n}@test.invalid" for n in ("jordan", "sam", "priya", "alex"))
    factory.execute("""INSERT INTO students (bu_id, name, email, program, start_term) VALUES ('UTEST101', 'Jordan A. Lee', @j, 'Computer Science', 'Fall 2026'),
        ('UTEST102', 'Sam Rivera', @s, 'Computer Science', 'Fall 2026'), ('UTEST103', 'Priya Patel', @p, 'Computer Science', 'Fall 2026'),
        ('UTEST104', 'Alex Kim', @a, 'Computer Science', 'Fall 2026')""", {"j": c.jordan, "s": c.sam, "p": c.priya, "a": c.alex})
    c.names = {r["email"]: r["name"] for r in factory.query("SELECT email, name FROM students")}
    c.stranger = f"{key}-stranger@test.invalid"
    c.storage = os.path.join(tempfile.gettempdir(), f"bu-intake-test-{c.tag}", "storage")
    c.storage_full = os.path.abspath(c.storage)
    c.gateway = gateway = RecordingGateway()
    c.analyzer = analyzer = FakeAnalyzer()
    c.no_model = NoModelMatcher()
    c.late_dispatcher = LateDispatcher()   # the real packet stage, once the scenarios that need it have built it
    c.staff_before = factory.scalar("SELECT value FROM rule_settings WHERE setting_key = 'staff.posting_email'") or ""
    c.cs_evaluators_before = [r["id"] for r in factory.query("SELECT id FROM evaluators WHERE department IN ('Computer Science', 'Biology') AND active = TRUE")]
    c.w = w = _wiring.build(factory, gateway, analyzer=analyzer, matcher=c.no_model, interpreter=CannedInterpreter(), info_dispatcher=c.late_dispatcher,
                            storage_root=c.storage, decision_key="intake-test-key-0123456789abcdef", mail_user=OWN)
    w.equivalencies.seed_demo()
    analyzer.lakeshore_id = w.format_repository.find_or_create_institution("Lakeshore Community College")[0]
    analyzer.harbor_id = w.format_repository.find_or_create_institution("Harbor College")[0]
    c.reuse_before = [(r["id"], r["times"]) for r in factory.query("SELECT equivalency_id AS id, times_reused AS times FROM equivalency_official")]

    c.created = []
    uid = {"n": 100}

    def msg(frm: str, subject: str, suffix: str, files: Sequence[MailAttachment] | None = None, headers: dict[str, str] | None = None,
            authenticated: bool = True, refs: Sequence[str] | None = None, body: str = "body") -> InboundMessage:
        analyzer.name = c.names.get(frm, "")
        h = dict(headers or {})
        if authenticated:
            h["Authentication-Results"] = GMAIL_PASS
        uid["n"] += 1
        return InboundMessage("INBOX", uid["n"], f"{key}-{suffix}@test.invalid", None, list(refs or []), frm, None, [OWN], subject,
                              datetime(2026, 10, 29, 9, 30, 0, tzinfo=timezone.utc), body, None, h, list(files or []))

    def file_bytes(name: str, size: int = 150 * 1024) -> bytes:
        """Content depends on the name, so two differently named files are different files (and have different hashes)."""
        seed = (key + name).encode("utf-8")
        return (seed * (size // len(seed) + 1))[:size]

    def pdf(name: str) -> MailAttachment:
        return MailAttachment(name, "application/pdf", file_bytes(name))

    def count(sql: str, **p: Any) -> int:
        return int(factory.scalar(sql, p) or 0)

    def submit(who: str, label: str, *files: MailAttachment) -> Submission:
        before = len(gateway.sent)
        r = w.processor.process(msg(who, f"{label} {key}", f"r-{label}", files))
        if r.case_id is not None:
            c.created.append(r.case_id)
        status = "" if r.case_id is None else w.cases.find(r.case_id).status
        return Submission(r, gateway.sent[-1] if len(gateway.sent) > before + 1 else None, status)

    def content_status(message_suffix: str, file: str) -> str | None:
        return factory.scalar("SELECT content_status FROM documents WHERE message_id = @id AND file_name = @file",
                              {"id": f"{key}-r-{message_suffix}@test.invalid", "file": file})

    c.msg, c.file_bytes, c.pdf, c.count, c.submit, c.content_status = msg, file_bytes, pdf, count, submit, content_status
    c.case_status = lambda case_id: w.cases.find(case_id).status
    c.last_move = lambda: gateway.moves[-1][2]
    c.course_status = lambda case_id, code: next(r for r in w.courses.get_for_matching(case_id) if r.code == code).status
    c.subj = lambda case_id: f"Re: [{case_id}] Transfer credit evaluation {key}"
    c.thread = lambda case_id: w.cases.find(case_id).thread_subject
    return c


def part_basic(c: SimpleNamespace) -> None:
    """A to W: the intake itself (tasks 2.6, 2.7, 3.8, 3.12)."""
    w, gateway, analyzer, check, key = c.w, c.gateway, c.analyzer, c.check, c.key
    cases, courses, documents, processor = w.cases, w.courses, w.documents, w.processor
    msg, pdf, count, submit, file_bytes = c.msg, c.pdf, c.count, c.submit, c.file_bytes
    conn, names, created, last_move, content_status = c.conn, c.names, c.created, c.last_move, c.content_status
    jordan, sam, priya, alex, stranger, storage_full = c.jordan, c.sam, c.priya, c.alex, c.stranger, c.storage_full

    # A. a new submission from an admitted student
    a = msg(jordan, f"My transcripts {key}", "a", [pdf("Lakeshore_CC_Transcript.pdf"), pdf("Harbor <College> & Co.pdf")], refs=["earlier@test.invalid"])
    ra = processor.process(a)
    case_id = ra.case_id
    if case_id is not None:
        created.append(case_id)
    check(ra.status.name == "Processed" and ra.decision.rule == "R5", f"A. student with transcripts -> R5, processed ({ra.detail})")
    check(case_id is not None and re.match(r"^BU-TC-\d{4}-\d{4}$", case_id) is not None, f"A. case ID has the BU-TC-YYYY-NNNN shape ({case_id})")
    row = None if case_id is None else cases.find(case_id)
    check(row is not None and row.status == "PARSED" and row.bu_id == "UTEST101" and row.thread_subject == f"[{case_id}] Transfer credit evaluation"
          and row.student_message_id == a.message_id, "A. case row saved: Jordan, PARSED once the documents were verified, thread subject carries the case tag")
    receipt = gateway.sent[0] if gateway.sent else None
    check(len(gateway.sent) == 1 and receipt.to == jordan and receipt.subject == (row.thread_subject if row else None), "A. exactly one receipt, to the student, with the case tag in the subject")
    check(receipt is not None and receipt.in_reply_to == a.message_id and list(receipt.references or []) == ["earlier@test.invalid", a.message_id],
          "A. receipt threads onto the student's message (In-Reply-To + References)")
    check(f"Case ID: {case_id}" in receipt.text_body and f"Hi {names[jordan].split(' ')[0]}," in receipt.text_body and "Lakeshore_CC_Transcript.pdf (150 KB)" in receipt.text_body
          and "Harbor <College> & Co.pdf" in receipt.text_body and "We could not use" not in receipt.text_body,
          "A. plain-text receipt has name, case ID and both files, and no 'could not use' section")
    check("Harbor &lt;College&gt; &amp; Co.pdf" in receipt.html_body and "<College>" not in receipt.html_body, "A. HTML receipt escapes a hostile file name")
    check(any(x[2] == f"BU-Transfer/Cases/{case_id}" for x in gateway.copies) and f"BU-Transfer/Cases/{case_id}" in gateway.ensured
          and any(m[2] == "BU-Transfer/01-Intake" for m in gateway.moves), "A. filed in 01-Intake and labelled with the case")
    check(count("SELECT COUNT(*) FROM processed_messages WHERE message_id = @id AND status = 'done' AND case_id = @caseId", id=a.message_id, caseId=case_id) == 1,
          "A. processed_messages: done, linked to the case")
    check(count("SELECT COUNT(*) FROM outbound_log WHERE case_id = @caseId AND kind = 'receipt' AND blocked = FALSE", caseId=case_id) == 1, "A. outbound_log: receipt recorded against the case")
    check(row is not None and row.receipt_message_id == "recorded-1@test.invalid", "A. receipt Message-ID stored on the case (for later threading)")

    # A (2.7). both files hashed, saved under the case, and recorded
    docs_a = conn.query("SELECT file_name, sha256, status, path FROM documents WHERE case_id = @caseId", {"caseId": case_id})
    expected = {n: file_hash.sha256_hex(file_bytes(n)) for n in ("Lakeshore_CC_Transcript.pdf", "Harbor <College> & Co.pdf")}
    check(len(docs_a) == 2 and all(d["status"] == "stored" and expected[d["file_name"]] == d["sha256"] for d in docs_a), "A. 2.7 documents: both rows 'stored' with the correct SHA-256")
    check(all(os.path.isfile(os.path.join(storage_full, d["path"])) and file_hash.sha256_hex(Path(os.path.join(storage_full, d["path"])).read_bytes()) == d["sha256"] for d in docs_a),
          "A. 2.7 the saved files exist and their bytes hash to the recorded SHA-256")
    check(all(d["path"].replace("\\", "/").startswith(f"cases/{case_id}/") and ".." not in d["path"] and "<" not in d["path"] and ">" not in d["path"] for d in docs_a),
          "A. 2.7 stored under storage/cases/<case-id>/ with a cleaned name")
    check(count("SELECT COUNT(*) FROM documents WHERE case_id = @caseId AND content_status = 'verified'", caseId=case_id) == 2,
          "A. 3.8 both documents were checked and are marked verified (a transcript in the student's own name)")
    check(cases.find(case_id).status == "PARSED" and len(gateway.sent) == 1, "A. 3.8 a clean submission gets only the receipt: no extra email, case becomes PARSED")

    saved = courses.get_by_case(case_id)
    check(len(saved) == 2 and all(x.code == "MATH 151" and x.credits_raw == 4 and x.calendar == "semester" and x.rule_outcome == "eligible" and x.credits_bu == 4
                                  and not x.evaluator_confirms for x in saved),
          "A. 3.12 each verified document's course is saved as printed, with the rules' verdict: eligible, 4.00 BU credits")
    check(all("one-year deadline" in x.rule_reasons_json and "Hub units" in x.rule_notes_json for x in saved) and all('"code"' in x.confidence_json for x in saved),
          "A. 3.12 the plain-English reasons, the Hub note and the field confidences are stored with each course")

    # B. the same message again (restart / duplicate delivery)
    rb = processor.process(a)
    check(rb.status.name == "AlreadyProcessed" and len(gateway.sent) == 1, "B. the same message again: no second receipt, no second case")
    check(count("SELECT COUNT(*) FROM documents WHERE case_id = @caseId", caseId=case_id) == 2, "B. ...and no duplicate document rows")
    check(len(courses.get_by_case(case_id)) == 2, "B. ...and no duplicate course rows")

    # C. a file for Jordan's own case that is not waiting for any syllabus: reviewed like a new document (here a transcript in the right name)
    sent_before_c = len(gateway.sent)
    rc = processor.process(msg(jordan, f"Re: [{case_id}] Transfer credit evaluation {key}", "c", [pdf("extra.pdf")]))
    check(rc.status.name == "Processed" and rc.decision.rule == "R4" and last_move() == "BU-Transfer/01-Intake" and len(gateway.sent) == sent_before_c
          and "reviewed as new documents" in rc.detail, "C. 4.3 R4: a file on a case that asked for no syllabus is reviewed as a new document; it verifies, so nothing is sent", rc.detail)
    check(count("SELECT COUNT(*) FROM documents WHERE case_id = @caseId AND file_name = 'extra.pdf' AND status = 'stored' AND kind = 'unclassified' AND content_status = 'verified'", caseId=case_id) == 1
          and cases.find(case_id).status == "PARSED", "C. 4.3 the file is stored and verified, and the case stays PARSED")

    # D. another person quoting Jordan's case tag
    rd = processor.process(msg(stranger, f"Re: [{case_id}] hello {key}", "d", [pdf("x.pdf")]))
    check(rd.status.name == "Processed" and rd.decision.rule == "R10" and last_move() == "BU-Transfer/98-Human-Review" and len(gateway.sent) == 1,
          "D. someone else's case tag -> R10 human review, no reply")

    # E. student, no attachment
    re_ = processor.process(msg(jordan, f"Hello {key}", "e"))
    check(re_.decision.rule == "R6" and gateway.sent[-1].subject == f"Re: Hello {key}" and "did not include an attachment" in gateway.sent[-1].text_body
          and last_move() == "BU-Transfer/02-Needs-Info", "E. no attachment -> R6, T2 asks for the transcript, filed in 02-Needs-Info")

    # F. student, attachment we cannot read
    rf = processor.process(msg(jordan, f"Re: Re: files {key}", "f", [MailAttachment("notes.txt", "text/plain", bytes(500))]))
    check(rf.decision.rule == "R6" and "could not open" in gateway.sent[-1].text_body and "notes.txt" in gateway.sent[-1].text_body and gateway.sent[-1].subject == f"Re: files {key}",
          "F. unreadable attachment -> R6, T2 names the file; one 'Re:' only")

    # G. stranger with a PDF
    sent_before_g = len(gateway.sent)
    rg = processor.process(msg(stranger, f"Please evaluate {key}", "g", [pdf("t.pdf")]))
    check(rg.decision.rule == "R7" and len(gateway.sent) == sent_before_g + 1 and gateway.sent[-1].to == stranger and "registered with your BU admission record" in gateway.sent[-1].text_body,
          "G. unknown sender -> R7, T3 tells them to use the registered email")

    # H. auto-reply, J. no authentication: quarantined, nothing sent
    sent_before_h = len(gateway.sent)
    rh = processor.process(msg(jordan, f"Automatic reply: hi {key}", "h", headers={"Auto-Submitted": "auto-replied"}))
    rj = processor.process(msg(jordan, f"Transcript {key}", "j", [pdf("t.pdf")], authenticated=False))
    check(rh.decision.rule == "R1" and rj.decision.rule == "R2" and len(gateway.sent) == sent_before_h and all(m[2] == "BU-Transfer/99-Quarantine" for m in gateway.moves[-2:]),
          "H/J. auto-reply and unauthenticated mail -> quarantine, nothing sent")

    # K. header injection through the subject
    sent_before_k = len(gateway.sent)
    processor.process(msg(stranger, f"Hi {key}\r\nBcc: victim@test.invalid", "k", [pdf("t.pdf")]))
    check(len(gateway.sent) == sent_before_k + 1 and "\n" not in gateway.sent[-1].subject and "\r" not in gateway.sent[-1].subject,
          "K. a CR/LF in the incoming subject cannot inject headers into our reply")

    # M (2.7). one email with a good file, an exact duplicate, a type we cannot read, and a hostile path
    good = pdf("t1.pdf")
    m1 = msg(sam, f"Sam transcripts {key}", "m", [good, MailAttachment("t1 copy.pdf", "application/pdf", good.content), MailAttachment("notes.txt", "text/plain", file_bytes("notes.txt", 400)),
                                                   MailAttachment("..\\..\\evil.pdf", "application/pdf", file_bytes("evil.pdf"))])
    rm = processor.process(m1)
    if rm.case_id is not None:
        created.append(rm.case_id)
    m_case = rm.case_id
    check(rm.status.name == "Processed" and rm.decision.rule == "R5" and m_case is not None and m_case != case_id, f"M. second submission opens its own case ({m_case})")
    docs_m = conn.query("SELECT file_name, status, reject_reason, path FROM documents WHERE case_id = @mCase", {"mCase": m_case})
    check(sum(1 for x in docs_m if x["status"] == "stored") == 2 and sum(1 for x in docs_m if x["status"] == "rejected") == 2, "M. 2 files stored, 2 rejected (duplicate, unreadable type)")
    check(any(x["file_name"] == "t1 copy.pdf" and "already received" in x["reject_reason"] for x in docs_m) and any(x["file_name"] == "notes.txt" and "cannot read" in x["reject_reason"] for x in docs_m),
          "M. rejected rows carry a plain-language reason")
    stored_m = [x["path"] for x in docs_m if x["status"] == "stored"]
    check(all(p.startswith(f"cases/{m_case}/") and ".." not in p and "\\" not in p and os.path.isfile(os.path.join(storage_full, p))
              and os.path.abspath(os.path.join(storage_full, p)).startswith(storage_full + os.sep) for p in stored_m), "M. every stored file is inside the case folder, even with a hostile name")
    check(not os.path.isfile(os.path.abspath(os.path.join(storage_full, "..", "evil.pdf"))) and not os.path.isfile(os.path.abspath(os.path.join(storage_full, "..", "..", "evil.pdf"))),
          "M. '..\\..\\evil.pdf' did not escape the storage folder")
    c.receipt_m = receipt_m = gateway.sent[-1]
    check("We could not use these file(s):" in receipt_m.text_body and "t1 copy.pdf (a copy of this file was already received)" in receipt_m.text_body
          and "notes.txt (a file type we cannot read)" in receipt_m.text_body and "We could not use" in receipt_m.html_body, "M. the receipt lists the files we could not use, with reasons")

    # N (2.7). a student attaches a program: quarantined, not saved, and told why
    cases_dir = os.path.join(storage_full, "cases")
    exe = MailAttachment("transcript.pdf.exe", "application/pdf", file_bytes("transcript.pdf.exe", 2000))
    sent_before_n = len(gateway.sent)
    rn = processor.process(msg(priya, f"My transcript {key}", "n", [exe, pdf("t2.pdf")]))
    check(rn.decision.rule == "R2" and last_move() == "BU-Transfer/99-Quarantine", "N. attachment with a double extension -> R2 quarantine")
    check(len(gateway.sent) == sent_before_n + 1 and gateway.sent[-1].to == priya and "transcript.pdf.exe" in gateway.sent[-1].text_body and "macro-enabled" in gateway.sent[-1].text_body
          and "t2.pdf" not in gateway.sent[-1].text_body and gateway.sent[-1].subject == f"Re: My transcript {key}",
          "N. the student is told which file was refused and what to send instead (only the unsafe file is named)")
    docs_n = conn.query("SELECT file_name, sha256, status, path, case_id FROM documents WHERE message_id = @id", {"id": f"{key}-n@test.invalid"})
    check(len(docs_n) == 2 and all(x["status"] == "rejected" and x["path"] is None and x["case_id"] is None for x in docs_n) and any(x["sha256"] == file_hash.sha256_hex(exe.content) for x in docs_n),
          "N. both attachments recorded as rejected with their SHA-256, no path, no case")
    check(len(os.listdir(cases_dir)) == len(created), "N. nothing from the quarantined message was written to disk (only the case folders exist)")

    # O. the same program from a stranger, or from a student whose sender check failed: quarantined, no reply at all
    sent_before_o = len(gateway.sent)
    ro1 = processor.process(msg(stranger, f"Open this {key}", "o1", [MailAttachment("run.js", "text/javascript", file_bytes("run.js", 300))]))
    ro2 = processor.process(msg(priya, f"Transcript {key}", "o2", [MailAttachment("macro.docm", "application/msword", file_bytes("macro.docm", 300))], authenticated=False))
    check(ro1.decision.rule == "R2" and ro2.decision.rule == "R2" and len(gateway.sent) == sent_before_o,
          "O. unsafe file from a stranger or an unauthenticated sender: quarantined silently (no reply to a possible forger)")

    # ---- 3.8: wrong content ----
    # P. one good transcript and one syllabus in the same email
    p = submit(priya, "mixed", pdf("transcript.pdf"), pdf("syllabus_cs112.pdf"))
    check(p.result.status.name == "Processed" and p.status == "PARSED" and last_move() == "BU-Transfer/01-Intake", "P. a good transcript plus a syllabus: the case goes on in 01-Intake")
    check(p.issues is not None and '"syllabus_cs112.pdf" looks like a course syllabus, not a transcript' in p.issues.text_body and 'transcript.pdf" looks' not in p.issues.text_body,
          "P. the student is told about the syllabus only")
    check(p.issues.subject.startswith("[BU-TC-") and p.issues.in_reply_to == cases.find(p.result.case_id).receipt_message_id, "P. the notice is in the case thread (same subject, replies to the receipt)")
    check(len(courses.get_by_case(p.result.case_id)) == 1, "P. 3.12 only the transcript's course is saved: nothing is kept from the syllabus")
    check(content_status("mixed", "transcript.pdf") == "verified" and content_status("mixed", "syllabus_cs112.pdf") == "not_a_transcript", "P. each document records its own result")

    # Q. only a syllabus
    q = submit(sam, "syllabus-only", pdf("syllabus_notes.pdf"))
    check(q.status == "NEEDS_INFO" and last_move() == "BU-Transfer/02-Needs-Info", "Q. only a syllabus: the case is NEEDS_INFO and the email goes to 02-Needs-Info")
    check(q.issues is not None and "Please reply to this email with the correct file attached" in q.issues.text_body and "A person at BU has also been told" not in q.issues.text_body,
          "Q. the student is asked for the transcript and no person is needed")
    check(len(courses.get_by_case(q.result.case_id)) == 0, "Q. 3.12 a syllabus leaves no course rows")

    # R. someone else's transcript
    rr = submit(sam, "wrong-person", pdf("someone_else.pdf"))
    c.rr = rr
    check(rr.status == "HUMAN_REVIEW" and last_move() == "BU-Transfer/98-Human-Review", "R. another person's transcript: the case is HUMAN_REVIEW and the email goes to 98-Human-Review")
    check(rr.issues is not None and "Riley M. Parker" in rr.issues.text_body and "does not match the name in your admission record" in rr.issues.text_body
          and "If your name has changed" in rr.issues.text_body and "A person at BU has also been told" in rr.issues.text_body,
          "R. the student is told whose name is on the file, that it does not match, and that a changed name is a valid reason")
    check("Rivera" not in rr.issues.text_body and "Rivera" not in rr.issues.html_body, "R. the message never reveals the name in the admission record")
    reason = conn.scalar("SELECT content_reason FROM documents WHERE message_id = @id", {"id": f"{key}-r-wrong-person@test.invalid"})
    check(content_status("wrong-person", "someone_else.pdf") == "name_mismatch" and reason is not None and "Riley" not in reason and "Parker" not in reason,
          "R. the record says name_mismatch and keeps no other person's name")
    check(len(courses.get_by_case(rr.result.case_id)) == 0, "R. 3.12 nothing is kept from another person's transcript: no course rows")

    # S. a scan, T. a Word file
    sc = submit(priya, "scan", pdf("scan_of_transcript.pdf"))
    check(sc.status == "HUMAN_REVIEW" and sc.issues is not None and "looks like a scan or a photo" in sc.issues.text_body and "Please reply" not in sc.issues.text_body,
          "S. a scan goes to a person and the student is not asked to resend")
    wd = submit(alex, "word", MailAttachment("transcript.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", file_bytes("transcript.docx", 5000)))
    check(wd.status == "HUMAN_REVIEW" and wd.issues is not None and "cannot read automatically yet" in wd.issues.text_body, "T. a Word file is kept for a person (no reader yet)")
    check(len(courses.get_by_case(sc.result.case_id)) == 0 and len(courses.get_by_case(wd.result.case_id)) == 0, "S/T. 3.12 a scan and a Word file produce no course rows (nothing readable yet)")

    # U. a fault of ours (the model is down): nothing is held or rejected
    sent_before_u = len(gateway.sent)
    u = submit(alex, "boom", pdf("boom.pdf"))
    check(u.status == "INTAKE" and last_move() == "BU-Transfer/01-Intake" and len(gateway.sent) == sent_before_u + 1,
          "U. when the check itself fails, the case stays in 01-Intake and only the receipt is sent",
          f"status {u.status}, moved to {last_move()}, emails sent {len(gateway.sent) - sent_before_u}")
    check(content_status("boom", "boom.pdf") == "check_failed" and "deferred" in u.result.detail, "U. the document is marked check_failed so it can be retried")

    # V. the model comes back: the retry checks the document that could not be checked, once, without a second notice
    analyzer.down = False
    from transfer_agent.cli.diagnostics.case_tools import CaseTools
    c.tools = tools = CaseTools(cases, w.identities, documents, courses, w.file_store, w.reviewer)
    sent_before_v = len(gateway.sent)
    retried = tools.retry(u.result.case_id)
    check(content_status("boom", "boom.pdf") == "verified" and cases.find(u.result.case_id).status == "PARSED" and len(courses.get_by_case(u.result.case_id)) == 1,
          "V. 3.12 the retry checks the deferred document: verified, its course saved, the case becomes PARSED", retried)
    check(len(gateway.sent) == sent_before_v, "V. a successful retry sends no email")
    check("no document is waiting" in tools.retry(u.result.case_id), "V. a second retry finds nothing to do (a checked document is never checked again)")
    listing = tools.describe(u.result.case_id)
    check("PARSED" in listing and "MATH 151" in listing and "eligible" in listing, "V. --case lists the case, its documents and its courses with the verdicts")

    # W. a person's hold is not undone by a later review of another document in the same case
    analyzer.down = True
    held = submit(alex, "held", pdf("scan_a.pdf"), pdf("boom_b.pdf"))
    check(held.status == "HUMAN_REVIEW" and content_status("held", "boom_b.pdf") == "check_failed", "W. a scan (person) and a document that could not be checked: the case is HUMAN_REVIEW")
    analyzer.down = False
    tools.retry(held.result.case_id)
    check(content_status("held", "boom_b.pdf") == "verified" and cases.find(held.result.case_id).status == "HUMAN_REVIEW",
          "W. after the retry verifies the second document, the person's hold on the case is NOT undone")


def cleanup(c: SimpleNamespace) -> None:
    """Removes everything the run created and puts the settings and the case counter back (runs even when a scenario crashed)."""
    conn, key = c.conn, c.key
    created = c.created
    # also find cases created by a run that crashed before it could record them
    created.extend(x for x in (r["case_id"] for r in conn.query("SELECT case_id FROM cases WHERE student_message_id LIKE @like", {"like": key + "%"})) if x not in created)
    cs = {"created": ids(created)}
    conn.execute("UPDATE rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", {"v": c.staff_before})
    for sql in ("DELETE FROM posting_items WHERE case_id IN @created",
                "DELETE FROM status_notifications WHERE case_id IN @created",
                "DELETE FROM info_answers WHERE case_id IN @created",
                "DELETE FROM evaluator_decisions WHERE packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id IN @created)",
                "DELETE FROM packet_items WHERE packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id IN @created)",
                "DELETE FROM evaluator_packets WHERE case_id IN @created"):
        conn.execute(sql, cs)
    conn.execute("DELETE FROM posting_batches WHERE recipient LIKE 'intaketest-%'")
    conn.execute("DELETE FROM equivalency_official WHERE approved_by LIKE 'intaketest-%'")
    conn.execute("DELETE FROM evaluators WHERE email LIKE 'intaketest-%'")
    if c.cs_evaluators_before:
        conn.execute("UPDATE evaluators SET active = TRUE WHERE id IN @ids", {"ids": c.cs_evaluators_before})
    for sql in ("DELETE FROM course_matches WHERE case_id IN @created",
                "DELETE FROM syllabus_requests WHERE case_id IN @created",
                "DELETE FROM reuse_log WHERE case_id IN @created"):
        conn.execute(sql, cs)
    for eq_id, times in c.reuse_before:
        conn.execute("UPDATE equivalency_official SET times_reused = @times WHERE equivalency_id = @id", {"id": eq_id, "times": times})
    conn.execute("DELETE FROM courses WHERE case_id IN @created", cs)
    conn.execute("DELETE FROM documents WHERE message_id LIKE @like OR case_id IN @created", {"like": key + "%", **cs})
    conn.execute("DELETE FROM processed_messages WHERE message_id LIKE @like", {"like": key + "%"})
    conn.execute("DELETE FROM outbound_log WHERE subject LIKE @like OR case_id IN @created OR to_address LIKE @like2", {"like": "%" + key + "%", "like2": key + "%", **cs})
    conn.execute("DELETE FROM cases WHERE case_id IN @created", cs)
    conn.execute("DELETE FROM students WHERE bu_id LIKE 'UTEST%'")
    if c.counter_before is None:
        conn.execute("DELETE FROM case_counters WHERE year = @year", {"year": c.year})
    else:
        conn.execute("UPDATE case_counters SET last_number = @n WHERE year = @year", {"n": c.counter_before, "year": c.year})
    shutil.rmtree(os.path.dirname(c.storage_full), ignore_errors=True)


def run_checks(factory: Any, schema: Any) -> bool:
    from transfer_agent.cli.diagnostics import _intake_evaluator, _intake_lookup

    t = Checker()
    c = build_context(factory, schema, t)
    try:
        part_basic(c)
        _intake_lookup.part_lookup(c)
        _intake_evaluator.part_evaluator(c)
        print()
        print("---- the notice about someone else's transcript, as the student receives it ----")
        print(c.rr.issues.text_body)
        print("---- the receipt for the second submission (some files skipped) ----")
        print(c.receipt_m.text_body)
        print("---- the refusal email ----")
        print(next(x for x in c.gateway.sent if "could not accept" in x.text_body).text_body)
        print("---------------------------------------------------------------------")
    finally:
        cleanup(c)
    print("ALL PASS" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    return exit_code(run_checks(attr(container, "sql_connection_factory"), attr(container, "schema_migrator")))

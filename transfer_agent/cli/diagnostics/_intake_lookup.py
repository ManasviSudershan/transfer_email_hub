"""IntakeTest scenarios X to SC (tasks 4.1 to 4.4 and the corrected-transcript flow): the equivalency lookup, the syllabus request, the replies to it, the
reminders with a moved clock, and a wrong transcript that is replaced."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from transfer_agent.domain.clock import OffsetClock
from transfer_agent.application.document_reviewer import ReviewStudent


def part_lookup(c: SimpleNamespace) -> None:
    w, gateway, analyzer, check, key = c.w, c.gateway, c.analyzer, c.check, c.key
    cases, courses, syllabus_repo, processor, stage, request_stage = w.cases, w.courses, w.syllabus_repo, w.processor, w.stage, w.request_stage
    msg, pdf, count, submit, conn, created = c.msg, c.pdf, c.count, c.submit, c.conn, c.created
    last_move, subj, thread = c.last_move, c.subj, c.thread
    names = c.names

    def reuses(case_ids) -> int:
        return int(conn.scalar("SELECT COUNT(*) FROM reuse_log WHERE case_id IN @ids", {"ids": list(case_ids) or ["none"]}))

    def total_reused() -> int:
        return int(conn.scalar("SELECT SUM(times_reused) FROM equivalency_official") or 0)

    # ---- 4.1: the equivalency lookup ----
    times_before = total_reused()

    # temporary students for these scenarios, removed again at the end
    tmp = {n: f"{key}-{n}@test.invalid" for n in ("xavier", "yara", "zane", "dana", "esme", "fay", "gus", "hana", "ivan")}
    c.tmp_a, c.tmp_b, c.tmp_c, c.tmp_d, c.tmp_e, c.tmp_f, c.tmp_g, c.tmp_h, c.tmp_i = (tmp[n] for n in ("xavier", "yara", "zane", "dana", "esme", "fay", "gus", "hana", "ivan"))
    tmp_a, tmp_b, tmp_c, tmp_d, tmp_e, tmp_f, tmp_g, tmp_h, tmp_i = (c.tmp_a, c.tmp_b, c.tmp_c, c.tmp_d, c.tmp_e, c.tmp_f, c.tmp_g, c.tmp_h, c.tmp_i)
    conn.execute("""INSERT INTO students (bu_id, name, email, program, start_term) VALUES ('UTEST001', 'Xavier Testa', @a, 'Computer Science', 'Fall 2026'),
        ('UTEST002', 'Yara Testb', @b, 'Computer Science', 'Fall 2026'), ('UTEST003', 'Zane Testc', @c, 'Computer Science', 'Fall 2026'),
        ('UTEST004', 'Dana Testd', @d, 'Computer Science', 'Fall 2026'), ('UTEST005', 'Esme Teste', @e, 'Computer Science', 'Fall 2026'),
        ('UTEST006', 'Fay Testf', @f, 'Computer Science', 'Fall 2026'), ('UTEST007', 'Gus Testg', @g, 'Computer Science', 'Fall 2026'),
        ('UTEST008', 'Hana Testh', @h, 'Computer Science', 'Fall 2026'), ('UTEST009', 'Ivan Testi', @i, 'Computer Science', 'Fall 2026')""",
                 {"a": tmp_a, "b": tmp_b, "c": tmp_c, "d": tmp_d, "e": tmp_e, "f": tmp_f, "g": tmp_g, "h": tmp_h, "i": tmp_i})
    for email, name in ((tmp_a, "Xavier Testa"), (tmp_b, "Yara Testb"), (tmp_c, "Zane Testc"), (tmp_d, "Dana Testd"), (tmp_e, "Esme Teste"),
                        (tmp_f, "Fay Testf"), (tmp_g, "Gus Testg"), (tmp_h, "Hana Testh"), (tmp_i, "Ivan Testi")):
        names[email] = name

    # X. a student whose transcript has three courses BU already approved and one it has not
    x = submit(tmp_a, "lookup-1", pdf("lakeshore_case.pdf"))
    c.x_case = x_case = x.result.case_id
    x_rows = courses.get_for_matching(x_case)

    def row(code: str, rows=None):
        found = [r for r in (rows if rows is not None else x_rows) if r.code == code]
        if len(found) != 1:
            raise RuntimeError("Sequence contains no matching element" if not found else "Sequence contains more than one matching element")
        return found[0]

    def st(code: str) -> str:
        return row(code).status

    check(st("MATH 151") == "MATCHED" and st("ECON 201") == "MATCHED" and st("PSYC 101") == "MATCHED" and st("CIS 210") == "AWAITING_SYLLABUS",
          "X. 4.1/4.2 three approved courses are MATCHED, the unknown one was a Maybe and is now AWAITING_SYLLABUS")
    check(row("MATH 151").bu_course == "CAS MA 123" and row("ECON 201").bu_course == "CAS EC 101" and row("PSYC 101").bu_course == "CAS PS 101" and row("MATH 151").match_source == "official",
          "X. 4.1 each is mapped to the BU course BU approved (MA 123, EC 101, PS 101)")
    check(row("CIS 210").match_source == "none" and "syllabus is needed" in (row("CIS 210").match_detail_json or ""), "X. 4.1 the Maybe says why: nothing known, a syllabus is needed")
    check(x.status == "AWAITING_SYLLABUS", "X. 4.1/4.2 with a Maybe left the case is not ready to post: a syllabus is requested and the case is AWAITING_SYLLABUS", x.status)
    check(last_move() == "BU-Transfer/03-Awaiting-Syllabus", "X. 4.2 the email is filed in 03-Awaiting-Syllabus")
    req = x.issues
    needed = req.text_body[req.text_body.index("For the courses below"):]
    check("Lakeshore Community College" in req.text_body and "CIS 210 Data Structures (Fall 2025)" in needed and "MATH 151" not in needed and "ECON 201" not in needed and "PSYC 101" not in needed,
          "X. 4.2 the request names exactly the course that needs a syllabus (CIS 210), with its school and term, and none of the approved ones")
    check("3 of your courses are already covered" in req.text_body and "MATH 151 Calculus I (Lakeshore Community College): counts as CAS MA 123 Calculus I, 4.00 BU credits" in req.text_body,
          "X. 4.2 the approved courses are listed separately, so the student knows nothing is needed for them")
    check('name each file with the course code (for example "CIS 210.pdf")' in req.text_body and "weekly topics" in req.text_body and "learning outcomes" in req.text_body
          and "old course pages" in req.text_body and "is new to us" not in req.text_body,
          "X. 4.2 it says what a good syllabus contains, where to look first, and (for a known school) no 'new to us' line")
    x_thread = cases.find(x_case)
    check(req.subject == x_thread.thread_subject and req.in_reply_to == x_thread.receipt_message_id, "X. 4.2 the request is in the case thread")
    req_rows = syllabus_repo.get_by_case(x_case)
    check(len(req_rows) == 1 and req_rows[0].status == "requested" and next(r for r in courses.get_for_matching(x_case) if r.code == "CIS 210").status == "AWAITING_SYLLABUS"
          and sum(1 for r in courses.get_for_matching(x_case) if r.status == "MATCHED") == 3,
          "X. 4.2 one request is logged and the course is AWAITING_SYLLABUS; the three approved courses stay MATCHED")
    check(reuses([x_case]) == 3 and total_reused() == times_before + 3, "X. 4.1 three reuses are logged and counted (no AI call was needed for them)")

    # Y. a second student with the same courses: the same decisions are reused, again for free (Case A2 in the plan)
    y = submit(tmp_b, "lookup-2", pdf("lakeshore_case.pdf"))
    c.y_case = y_case = y.result.case_id
    y_rows = courses.get_for_matching(y_case)
    check(sum(1 for r in y_rows if r.status == "MATCHED") == 3 and sum(1 for r in y_rows if r.status == "AWAITING_SYLLABUS") == 1 and reuses([y_case]) == 3 and total_reused() == times_before + 6,
          "Y. 4.1 a second student gets the same three decisions applied; the reuse counters show 6 in total")
    check(count("SELECT COUNT(*) FROM reuse_log WHERE case_id = @id AND step = 'exact' AND saved_llm_call = TRUE", id=y_case) == 3, "Y. 4.1 each reuse is logged as step 'exact' with an AI call saved")

    # Z. running the stage again must not count the same reuse twice
    again = stage.run(x_case, "Economics", "MATCHING")
    check(again.matched == 0 and again.maybe == 0 and reuses([x_case]) == 3, "Z. 4.1 running the stage again changes nothing (no double counting)")
    sent_before_repeat = len(gateway.sent)
    repeat = request_stage.run(cases.find(x_case), ReviewStudent("Xavier Testa", tmp_a, "Fall 2026", "Computer Science"))
    check(not repeat.sent and len(gateway.sent) == sent_before_repeat, "Z. 4.2 a course is asked for once: running the request stage again sends nothing", repeat.summary)

    # H. a school new to us (Harbor College, unverified): the request also invites a catalogue link
    h = submit(tmp_a, "lookup-harbor", pdf("harbor_case.pdf"))
    check(h.issues is not None and "Harbor College" in h.issues.text_body and "CS 12 Introduction to Programming (Winter Quarter 2026)" in h.issues.text_body
          and "Harbor College is new to us, so you can also send a link to the course page" in h.issues.text_body,
          "H. 4.2 an unverified school is flagged and the student may send a catalogue link instead")
    check("Harbor College" in h.issues.html_body and "is new to us" in h.issues.html_body, "H. 4.2 the HTML version carries the same content")

    # AA. 4.3 the student replies to the request with the file named after the course
    sent_before_aa = len(gateway.sent)
    aa = processor.process(msg(tmp_a, subj(x_case), "aa", [pdf("CIS 210 syllabus.pdf")]))
    check(aa.status.name == "Processed" and aa.decision.rule == "R4" and last_move() == "BU-Transfer/04-Matching",
          "AA. 4.3 the reply is processed (R4) and filed in 04-Matching because every syllabus is in", aa.detail)
    aa_req = syllabus_repo.get_by_case(x_case)[0]
    aa_doc = conn.query_one("SELECT kind, content_status, doc_id FROM documents WHERE case_id = @xCase AND file_name = 'CIS 210 syllabus.pdf'", {"xCase": x_case})
    check(aa_req.status == "received" and aa_doc["kind"] == "syllabus" and aa_doc["content_status"] == "syllabus_attached"
          and conn.scalar("SELECT received_doc_id FROM syllabus_requests WHERE request_id = @id", {"id": aa_req.request_id}) == aa_doc["doc_id"],
          "AA. 4.3 the request is marked received and points at the stored file, which is marked as a syllabus")
    check(next(r for r in courses.get_for_matching(x_case) if r.code == "CIS 210").status == "MATCH_PROPOSED" and cases.find(x_case).status == "READY_FOR_EVALUATOR",
          "AA. 4.3 + 5.x the syllabus arrived, the matcher ran (the junk file cannot be read, so a person must read it): the course is MATCH_PROPOSED and the case READY_FOR_EVALUATOR")
    aa_match = w.match_repo.get_by_case(x_case)[0]
    check(aa_match.kind == "NeedsReview" and aa_match.source == "unreadable" and aa_match.confidence == "Low" and c.no_model.calls == 0,
          "AA. 5.x an unreadable syllabus is not guessed at: a NeedsReview recommendation, no model call", aa_match.summary)
    ack = gateway.sent[-1]
    check(len(gateway.sent) == sent_before_aa + 1 and ack.to == tmp_a and ack.subject == cases.find(x_case).thread_subject
          and "CIS 210 Data Structures (Lakeshore Community College): the file CIS 210 syllabus.pdf" in ack.text_body and "That is every syllabus we asked for" in ack.text_body
          and "still waiting" not in ack.text_body, "AA. 4.3 one acknowledgement in the case thread names the course and says nothing is missing", ack.text_body)
    check(ack.in_reply_to == f"{key}-aa@test.invalid" and "every syllabus we asked for" in ack.html_body, "AA. 4.3 the acknowledgement replies to the student's message and has an HTML version")

    # AB. the same file again: nothing is waiting any more
    sent_before_ab = len(gateway.sent)
    ab = processor.process(msg(tmp_a, subj(x_case), "ab", [pdf("CIS 210 syllabus.pdf")]))
    check(ab.status.name == "Processed" and last_move() == "BU-Transfer/98-Human-Review" and len(gateway.sent) == sent_before_ab + 1 and syllabus_repo.get_by_case(x_case)[0].status == "received"
          and 'We could not use "CIS 210 syllabus.pdf": a copy of this file was already received' in gateway.sent[-1].text_body and "not the old one" in gateway.sent[-1].text_body,
          "AB. 4.3 a repeated file after everything arrived goes to a person, changes no request, and the student is told the file was already received", ab.detail)

    # AC. one file, one course waiting, no code in the name: attached by elimination, and the acknowledgement says so
    ac = processor.process(msg(tmp_b, subj(y_case), "ac", [pdf("my_notes.pdf")]))
    ac_req = syllabus_repo.get_by_case(y_case)[0]
    check(ac.status.name == "Processed" and ac_req.status == "received" and "the only one still missing" in gateway.sent[-1].text_body and last_move() == "BU-Transfer/04-Matching",
          "AC. 4.3 the only file for the only waiting course is attached even without a code in its name (and the student is told)", ac.detail)

    # AE. a link in a signature is not a syllabus: it is a question, which the status agent will answer
    ae = processor.process(msg(tmp_a, subj(x_case), "ae", body="Thanks!\n--\nAlex Student https://example.test/profile"))
    check(ae.status.name == "Processed" and ae.decision.rule == "R9" and "question answered with the status update" in ae.detail,
          "AE. 4.3 a plain link with no course code stays a question (R9), not a syllabus: it is answered with the status update", ae.detail)

    # G. an approved decision that maps to a BU-ONLY course cannot stand (Group C)
    lake = analyzer.lakeshore_id
    conn.execute("""INSERT INTO equivalency_official (institution_id, code_normalised, credits, bu_course, bu_credits, approved_by, scope, status)
                    VALUES (@lake, 'CIS 350', 4, 'CAS CS 320', 4, 'test', 'reusable', 'active')""", {"lake": lake})
    try:
        grp = submit(tmp_c, "lookup-groupc", pdf("lakeshore_groupc.pdf"))
        g_row = courses.get_for_matching(grp.result.case_id)
        if len(g_row) != 1:
            raise RuntimeError("Sequence contains no matching element" if not g_row else "Sequence contains more than one matching element")
        g_row = g_row[0]
        check(g_row.status == "AWAITING_SYLLABUS" and g_row.match_source == "official-blocked" and "BuOnlyCourse" in (g_row.program_flags_json or "") and "Block" in (g_row.program_flags_json or ""),
              "G. 4.1 + 3.4 an approved decision mapping to CS 320 (BU only) is blocked: back to a Maybe with the reason, and its syllabus is requested for the evaluator",
              f"{g_row.status} / {g_row.match_source}")

        # AD. 4.3 two files that name no course: both kept, neither guessed, the student is asked to rename them; then a link next to the code
        g_case = grp.result.case_id
        sent_before_ad = len(gateway.sent)
        ad = processor.process(msg(tmp_c, subj(g_case), "ad", [pdf("scan1.pdf"), pdf("scan2.pdf")]))
        ad_ack = gateway.sent[-1]
        check(ad.status.name == "Processed" and last_move() == "BU-Transfer/03-Awaiting-Syllabus" and syllabus_repo.get_by_case(g_case)[0].status == "requested"
              and count("SELECT COUNT(*) FROM documents WHERE case_id = @gCase AND kind = 'unassigned'", gCase=g_case) == 2,
              "AD. 4.3 two files that fit no course are stored as unassigned; the request stays open; the email stays in 03-Awaiting-Syllabus", ad.detail)
        check(len(gateway.sent) == sent_before_ad + 1 and "We could not tell which course these belong to" in ad_ack.text_body and "scan1.pdf" in ad_ack.text_body and "scan2.pdf" in ad_ack.text_body
              and "We are still waiting for" in ad_ack.text_body and "CIS 350" in ad_ack.text_body and "name each file with the course code" in ad_ack.text_body,
              "AD. 4.3 the acknowledgement lists the unmatched files, asks for the code in the name, and still lists CIS 350 as missing", ad_ack.text_body)
        link = "https://catalog.lakeshore.test/courses/cis350"
        af = processor.process(msg(tmp_c, subj(g_case), "af", body=f"Hi, I could not find the PDF.\nCIS 350 course page: {link}\nThanks"))
        af_req = syllabus_repo.get_by_case(g_case)[0]
        check(af.decision.rule == "R4" and af_req.status == "received" and conn.scalar("SELECT source_url FROM syllabus_requests WHERE request_id = @id", {"id": af_req.request_id}) == link
              and last_move() == "BU-Transfer/04-Matching" and cases.find(g_case).status == "READY_FOR_EVALUATOR" and w.match_repo.get_by_case(g_case)[0].source == "link",
              "AF. 4.3 a link next to the course code completes the request (the link is stored; nothing is fetched); a person must read the page, so the recommendation is NeedsReview", af.detail)
    finally:
        conn.execute("DELETE FROM equivalency_official WHERE institution_id = @lake AND code_normalised = 'CIS 350'", {"lake": lake})

    # RA-RG. 4.4 reminders at day 5 and 10, escalation at day 14, driven by a moved clock; only this test's case is looked at
    d_case = submit(tmp_d, "reminders", pdf("lakeshore_case.pdf")).result.case_id
    only_d = [d_case]

    def remind(days: float):
        return w.make_reminders(OffsetClock(timedelta(days=days))).run(only_d)

    def level() -> int:
        return int(conn.scalar("SELECT MAX(reminders_sent) FROM syllabus_requests WHERE case_id = @dCase", {"dCase": d_case}))

    check(cases.find(d_case).status == "AWAITING_SYLLABUS", "RA. 4.4 the test case is waiting for a syllabus")
    sent_before_r = len(gateway.sent)
    r4 = remind(4)
    check(r4.reminded == 0 and r4.escalated == 0 and len(gateway.sent) == sent_before_r and level() == 0, "RA. 4.4 day 4: nothing is sent yet")

    r5 = remind(5.5)
    rem1 = gateway.sent[-1]
    check(r5.reminded == 1 and len(gateway.sent) == sent_before_r + 1 and rem1.to == tmp_d and rem1.subject == cases.find(d_case).thread_subject and level() == 1,
          "RB. 4.4 day 5: one reminder in the case thread", r5.summary)
    check(("This is a reminder for case " + d_case) in rem1.text_body and "CIS 210 Data Structures (Lakeshore Community College)" in rem1.text_body and "final" not in rem1.text_body
          and "5 days ago" in rem1.text_body and "CIS 210" in rem1.html_body, "RB. 4.4 it names what is missing and the days waited; the first one is not 'final'", rem1.text_body)

    again5 = remind(6)
    check(again5.reminded == 0 and len(gateway.sent) == sent_before_r + 1, "RC. 4.4 day 6: no second copy of the same reminder")

    r10 = remind(10.5)
    rem2 = gateway.sent[-1]
    check(r10.reminded == 1 and len(gateway.sent) == sent_before_r + 2 and level() == 2 and "final reminder" in rem2.text_body and "will contact you" in rem2.text_body,
          "RD. 4.4 day 10: the second reminder says it is the final one and that a person will follow up", r10.summary)

    sent_before_esc = len(gateway.sent)
    r15 = remind(15)
    check(r15.escalated == 1 and r15.reminded == 0 and cases.find(d_case).status == "HUMAN_REVIEW" and len(gateway.sent) == sent_before_esc and level() == 3,
          "RE. 4.4 day 14+: the case goes to a person (HUMAN_REVIEW), and the student is not emailed again", r15.summary)
    r30 = remind(30)
    check(r30.reminded == 0 and r30.escalated == 0 and len(gateway.sent) == sent_before_esc, "RF. 4.4 later runs do nothing more for that case")

    # RG. a student who replies after the escalation still gets the syllabus attached and the case moves on
    late_reply = processor.process(msg(tmp_d, subj(d_case), "rg", [pdf("CIS 210.pdf")]))
    check(late_reply.decision.rule == "R4" and syllabus_repo.get_by_case(d_case)[0].status == "received" and cases.find(d_case).status == "READY_FOR_EVALUATOR",
          "RG. 4.4 + 4.3 a late reply after escalation is still accepted and the case moves on", late_reply.detail)
    r40 = remind(40)
    check(r40.reminded == 0 and r40.escalated == 0, "RH. 4.4 a received syllabus is never reminded about")

    # SA-SC. the student sent someone else's transcript, is told, and replies with the right one (the real case BU-TC-2026-0006)
    wrong = submit(tmp_e, "wrong-first", pdf("someone_else.pdf"))
    e_case = wrong.result.case_id
    check(wrong.status == "HUMAN_REVIEW", "SA. 4.3 the wrong person's transcript holds the case (HUMAN_REVIEW)")
    sent_before_s = len(gateway.sent)
    again2 = processor.process(msg(tmp_e, subj(e_case), "wrong2", [pdf("someone_else_again.pdf")]))
    check(again2.decision.rule == "R4" and cases.find(e_case).status == "HUMAN_REVIEW" and last_move() == "BU-Transfer/98-Human-Review"
          and len(gateway.sent) == sent_before_s + 1 and "does not match the name" in gateway.sent[-1].text_body,
          "SB. 4.3 a second wrong file keeps the case with a person and tells the student again", again2.detail)
    fix = processor.process(msg(tmp_e, subj(e_case), "fix", [pdf("my_own_transcript.pdf")]))
    e_docs = conn.query("SELECT file_name, content_status FROM documents WHERE case_id = @eCase AND status = 'stored'", {"eCase": e_case})
    own = [d for d in e_docs if d["file_name"] == "my_own_transcript.pdf"]
    check(fix.decision.rule == "R4" and len(own) == 1 and own[0]["content_status"] == "verified"
          and all(d["content_status"] == "superseded" for d in e_docs if d["file_name"].startswith("someone_else")),
          "SC. 4.3 the corrected transcript verifies and the wrong ones are marked superseded (kept on file)", fix.detail)
    e_status = cases.find(e_case).status
    check(e_status != "HUMAN_REVIEW" and last_move() != "BU-Transfer/98-Human-Review" and len(courses.get_by_case(e_case)) == 1,
          "SC. 4.3 the hold is released: the case goes on and the corrected transcript's course is saved (nothing was kept from the wrong ones)", f"{e_status} / {last_move()}")

    c.times_before = times_before

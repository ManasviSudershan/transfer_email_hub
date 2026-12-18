"""IntakeTest scenarios MA to the end (phases 5 to 7): the matcher with a scripted model answer, the evaluator packets and tokens, the evaluator's replies
and CONFIRM, the status updates the student receives, the posting-ready list and the closing of cases."""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote as url_quote

from transfer_agent.domain.decisions import decision_token
from transfer_agent.domain.decisions.decision_token import TokenCheck
from transfer_agent.cli.diagnostics._common import find_repo_root, hmac_key_bytes
from transfer_agent.cli.diagnostics._standins import CannedMatcher, mc_wrong_case
from transfer_agent.mail.mail_models import MailAttachment
from transfer_agent.agents.documents import pdf_text_extractor

CSV_HEADER = "bu_id,student_name,case_id,transfer_school,transfer_course,transfer_title,term,transfer_credits,bu_course,bu_title,bu_credits_awarded,grade,approved_by,decision_date,decision_source"


def part_evaluator(c: SimpleNamespace) -> None:
    w, gateway, check, key = c.w, c.gateway, c.check, c.key
    cases, courses, processor, syllabus_repo = w.cases, w.courses, w.processor, w.syllabus_repo
    packet_repo, posting_stage, status_stage = w.packet_repo, w.posting_stage, w.status_stage
    msg, pdf, submit, conn, last_move, subj, thread = c.msg, c.pdf, c.submit, c.conn, c.last_move, c.subj, c.thread
    tmp_a, tmp_b, tmp_c, tmp_d, tmp_e, tmp_f, tmp_g, tmp_h, tmp_i = c.tmp_a, c.tmp_b, c.tmp_c, c.tmp_d, c.tmp_e, c.tmp_f, c.tmp_g, c.tmp_h, c.tmp_i
    x_case, y_case = c.x_case, c.y_case
    qa_token_re = re.compile(r"\[(DEC-[^\]]+)\]")

    def scalar_int(sql: str, **p) -> int:
        return int(conn.scalar(sql, p) or 0)

    def one(items, what: str = "element"):
        items = list(items)
        if len(items) != 1:
            raise RuntimeError(f"Sequence contains {'no' if not items else 'more than one'} matching {what}")
        return items[0]

    def status(case_id: str, code: str) -> str:
        return one(r for r in courses.get_for_matching(case_id) if r.code == code).status

    def case_status(case_id: str) -> str:
        return cases.find(case_id).status

    # MA-MD. Phase 5 offline: a real student syllabus PDF, the real BU syllabi in the database, a canned model answer; the cache serves the second student
    root = find_repo_root()
    syllabus_dir = (root or Path(".")) / "data" / "synthetic" / "student_syllabi"
    syllabus_file = syllabus_dir / "CIS 210.pdf"
    if not (syllabus_file.is_file() and scalar_int("SELECT COUNT(*) FROM bu_syllabi WHERE course_code = 'CAS CS 112' AND is_current = TRUE") == 1):
        print("SKIP  MA-MD: the BU syllabi are not loaded or student_syllabi/CIS 210.pdf is missing (run --load-bu-syllabi first)")
        return

    syllabus_bytes = syllabus_file.read_bytes()
    student_text = pdf_text_extractor.extract(syllabus_bytes).text
    canned = CannedMatcher(student_text)
    match_repo = w.match_repo
    stage2 = w.make_matching_stage(canned)

    # two students, each with a Lakeshore CIS 210 in a new case: fresh submissions
    mc1 = submit(tmp_f, "match-1", pdf("lakeshore_case.pdf")).result.case_id
    mr1 = processor.process(msg(tmp_f, subj(mc1), "ma", [MailAttachment("CIS 210.pdf", "application/pdf", syllabus_bytes)]))
    # the processor's own stage used the no-model matcher, which must not have been needed: the PDF is readable, so it WAS asked and failed; run ours
    rows_after = courses.get_for_matching(mc1)
    run1 = stage2.run_for_case(mc1)
    recs1 = match_repo.get_by_case(mc1)
    rec1 = recs1[0] if len(recs1) == 1 else None
    check(rec1 is not None and rec1.kind == "Equivalent" and rec1.bu_course == "CAS CS 112" and rec1.source == "ai" and canned.calls == 1,
          "MA. 5.x a readable syllabus: candidates found in the real BU syllabi, one model call, an Equivalent recommendation to CAS CS 112 with its evidence stored",
          f"{run1.summary} / {one(r for r in rows_after if r.code == 'CIS 210').status} / {mr1.detail}")
    check(status(mc1, "CIS 210") == "MATCH_PROPOSED" and case_status(mc1) == "READY_FOR_EVALUATOR", "MA. 5.x the course is MATCH_PROPOSED and the case READY_FOR_EVALUATOR")
    check("verified_overlap" in rec1.decision_json and "CAS CS 112" in rec1.candidates_json and "CAS CS 320" not in rec1.candidates_json,
          "MA. 5.x the stored decision carries the verified evidence and the list of BU courses offered (never a BU-only course)")

    # the same syllabus from a second student: served from the cache, no second model call (task 5.6)
    mc2 = submit(tmp_g, "match-2", pdf("lakeshore_case.pdf")).result.case_id
    processor.process(msg(tmp_g, subj(mc2), "mb", [MailAttachment("CIS 210.pdf", "application/pdf", syllabus_bytes)]))
    courses.set_status(one(r for r in courses.get_for_matching(mc2) if r.code == "CIS 210").course_id, "SYLLABUS_RECEIVED")   # undo the processor's attempt, as a restart would
    run2 = stage2.run_for_case(mc2)
    rec2 = one(match_repo.get_by_case(mc2))
    check(canned.calls == 1 and rec2.source == "cache" and rec2.kind == "Equivalent" and rec2.bu_course == "CAS CS 112",
          "MB. 5.6 the same syllabus again (another student): the stored answer is reused, no model call, same recommendation", run2.summary)

    # PA-PG. Phase 6 (6.1, 6.2, 6.7): the evaluator packet for mc1, whose recommendation is Equivalent to CAS CS 112
    eval_email = f"{key}-evaluator@test.invalid"
    conn.execute("UPDATE evaluators SET active = FALSE WHERE department = 'Computer Science'")   # restored at the end
    conn.execute("INSERT INTO evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Test Evaluator', @e)", {"e": eval_email})
    packet_stage = w.make_packet_stage()
    c.late_dispatcher.inner = packet_stage

    def reset_to_proposed(case_id: str) -> None:
        courses.set_status(one(r for r in courses.get_for_matching(case_id) if r.code == "CIS 210").course_id, "MATCH_PROPOSED")   # as after matching
        cases.set_status(case_id, "READY_FOR_EVALUATOR")

    reset_to_proposed(mc1)
    sent_before_packet = len(gateway.sent)
    pr = packet_stage.run_for_case(mc1)
    packet_mail = gateway.sent[-1]
    packets1 = packet_repo.get_by_case(mc1)
    check(pr.packets == 1 and pr.courses == 1 and len(gateway.sent) == sent_before_packet + 1 and packet_mail.to == eval_email and len(packets1) == 1
          and packets1[0].version == 1 and packets1[0].status == "open" and packets1[0].department == "Computer Science",
          "PA. 6.1 one packet, to the evaluator of the department that owns CAS CS 112, version 1 and open", pr.summary)
    m = qa_token_re.search(packet_mail.subject)
    token_in_subject = m.group(1) if m else ""
    check(packet_mail.subject.startswith(f"[{mc1}][DEC-") and "Fay Testf" in packet_mail.subject and "Computer Science" in packet_mail.subject and "\n" not in packet_mail.subject,
          "PA. 6.1 the subject carries the case tag, the signed token, the student and the department", packet_mail.subject)
    body = packet_mail.text_body
    check("Dear Dr. Test Evaluator" in body and "C1: CIS 210 Data Structures" in body and "RECOMMENDATION: EQUIVALENT to CAS CS 112" in body and "Closest BU courses:" in body
          and "CAS CS 112 Introduction to Computer Science 2 (4 credits)" in body and "verified overlap(s)" in body and "every one is only a recommendation" in body,
          "PA. 6.1 the packet names the course, the recommendation, the closest BU courses with their evidence counts, and says it is only a recommendation", body)
    check("Side by side (CAS CS 112)" in body and 'Student syllabus: "' in body and 'BU syllabus:      "' in body and "official BU syllabus (Fall 2026, v1.0)" in body
          and "Student syllabus: attached as CIS 210.pdf" in body,
          "PA. 6.7 quoted evidence is shown side by side, with the origin of the BU text (official BU syllabus, term, version) and where the student's syllabus is", body)
    atts = list(packet_mail.attachments or [])
    check(any(a.file_name == "CIS 210.pdf" and a.content == syllabus_bytes for a in atts) and any(a.file_name == "CAS_CS_112_Syllabus.pdf" and len(a.content) > 10_000 for a in atts)
          and len({a.file_name for a in atts}) == len(atts),
          "PA. 6.7 both syllabi are attached: the student's file exactly as received and the official BU PDF (each once)")
    check("C1: APPROVE CAS CS 112" in body and "C1: ELECTIVE <credits>" in body and "mailto:" in body and "C1%3A%20APPROVE%20CAS%20CS%20112" in body and url_quote(packet_mail.subject, safe="") in body,
          "PA. 6.1 how to answer is explained, and the ready-made reply link has the subject (with the token) and the line C1: APPROVE CAS CS 112")
    html = packet_mail.html_body
    check("<table" in html and "The same topics in both syllabi" in html and "Your decision for C1" in html and "AI recommendation" in html and "&amp;body=" in html,
          "PA. 6.1 the HTML version has the tables and a correctly escaped reply link")
    items1 = packet_repo.get_items(packets1[0].packet_id)
    check(status(mc1, "CIS 210") == "WITH_EVALUATOR" and case_status(mc1) == "WITH_EVALUATOR" and len(items1) == 1 and items1[0].item_no == 1,
          "PB. 6.1 the course is WITH_EVALUATOR, the case is WITH_EVALUATOR, and the packet item C1 points at the course")

    verifier = w.verifier
    hmac_key = hmac_key_bytes(w.decision_options)
    check(verifier.verify(token_in_subject, eval_email) and verifier.verify(token_in_subject, eval_email.upper()), "PC. 6.2 the token verifies for the evaluator it was sent to (any letter case)")
    check(not verifier.verify(token_in_subject, tmp_f) and not verifier.verify(token_in_subject, "someone.else@test.invalid"),
          "PC. 6.2 the same token from any other address is rejected (a forwarded packet)")
    forged = token_in_subject[:-1] + ("1" if token_in_subject[-1] == "0" else "0")
    pid = packets1[0].packet_id
    check(not verifier.verify(forged, eval_email) and not verifier.verify(token_in_subject.replace(f"DEC-{pid}.", f"DEC-{pid + 1}."), eval_email)
          and not verifier.verify("DEC-abc", eval_email) and not verifier.verify(None, eval_email),
          "PC. 6.2 a changed signature, a changed packet number, garbage and no token are all rejected")
    check(decision_token.verify(hmac_key, token_in_subject, mc_wrong_case(mc1), eval_email) == TokenCheck.BadSignature, "PC. 6.2 the token does not verify for a different case")

    # route a reply: valid token from the evaluator -> R3; forged or stranger -> R3b quarantine
    ok_reply = processor.process(msg(eval_email, f"Re: {packet_mail.subject}", "pe1", body="C1: APPROVE CAS CS 112"))
    check(ok_reply.decision.rule == "R3" and ok_reply.status.name == "Processed", "PD. 6.2 a reply with the valid token from the evaluator is recognised (R3) and read",
          f"{ok_reply.decision.rule} {ok_reply.status.name} {ok_reply.detail}")
    forged_reply = processor.process(msg(eval_email, f"Re: [{mc1}][{forged}] Decision needed", "pe2", body="C1: APPROVE CAS CS 112"))
    check(forged_reply.decision.rule == "R3b" and forged_reply.status.name == "Processed" and last_move() == "BU-Transfer/99-Quarantine",
          "PD. 6.2 + 6.6 the evaluator's own address with a forged token is quarantined (R3b)", forged_reply.decision.rule)
    stranger_reply = processor.process(msg(tmp_f, f"Re: {packet_mail.subject}", "pe3", body="C1: APPROVE CAS CS 112"))
    check(stranger_reply.decision.rule == "R3b" and last_move() == "BU-Transfer/99-Quarantine", "PD. 6.2 + 6.6 a real token sent by a student (not an evaluator) is quarantined (R3b)", stranger_reply.decision.rule)

    # a newer packet makes the older token invalid
    reset_to_proposed(mc1)
    packet_stage.run_for_case(mc1)
    packets2 = packet_repo.get_by_case(mc1)
    new_token = qa_token_re.search(gateway.sent[-1].subject).group(1)
    packet2_subject = gateway.sent[-1].subject
    check(len(packets2) == 2 and packets2[0].status == "superseded" and packets2[1].version == 2 and packets2[1].status == "open"
          and verifier.verify(token_in_subject, eval_email) and verifier.verify(new_token, eval_email),
          "PE. 6.2 a second packet makes the first one superseded; both tokens are still genuine (they are signed)")
    sent_before_old = len(gateway.sent)
    proposed_before_old = scalar_int("SELECT COUNT(*) FROM evaluator_decisions WHERE status = 'proposed'")
    old_reply = processor.process(msg(eval_email, f"Re: {packet_mail.subject}", "pe4", body="C1: ELECTIVE 4"))
    check(old_reply.decision.rule == "R3" and old_reply.status.name == "Processed" and last_move() == "BU-Transfer/90-Evaluator-Replies" and len(gateway.sent) == sent_before_old + 1
          and "replaced by a newer one" in gateway.sent[-1].text_body and scalar_int("SELECT COUNT(*) FROM evaluator_decisions WHERE status = 'proposed'") == proposed_before_old,
          "PE. 6.2 a genuine reply to the replaced packet is not quarantined: the evaluator is told it was replaced and nothing changes", old_reply.detail)

    # no evaluator for the department: nothing is sent, the courses wait, a warning is the result
    reset_to_proposed(mc1)
    conn.execute("UPDATE evaluators SET active = FALSE WHERE email = @e", {"e": eval_email})
    sent_before_none = len(gateway.sent)
    no_eval = packet_stage.run_for_case(mc1)
    check(no_eval.packets == 0 and len(gateway.sent) == sent_before_none and "no active evaluator" in no_eval.summary and status(mc1, "CIS 210") == "MATCH_PROPOSED",
          "PF. 6.1 with no active evaluator for the department nothing is sent and the course keeps waiting", no_eval.summary)
    conn.execute("UPDATE evaluators SET active = TRUE WHERE email = @e", {"e": eval_email})

    # PG-PO. Phase 6 (6.3, 6.5): the evaluator answers the open packet (version 2) of mc1
    courses.set_status(one(r for r in courses.get_for_matching(mc1) if r.code == "CIS 210").course_id, "WITH_EVALUATOR")
    cases.set_status(mc1, "WITH_EVALUATOR")
    dec_repo = w.decision_repo

    def reply(suffix: str, text: str):
        return processor.process(msg(eval_email, "Re: " + packet2_subject, suffix, body=text))

    p2_id = packets2[1].packet_id
    sent_before_read = len(gateway.sent)
    pg = reply("pg", "C1: APPROVE CAS CS 112\n\nOn Mon, 2 Nov 2026 the system wrote:\n> C1: ELECTIVE 4\n> C9: DENY")
    read_back = gateway.sent[-1]
    check(pg.status.name == "Processed" and last_move() == "BU-Transfer/90-Evaluator-Replies" and len(gateway.sent) == sent_before_read + 1 and read_back.to == eval_email,
          "PG. 6.3 a reply is read, saved as a PROPOSAL, filed in 90-Evaluator-Replies, and read back to the evaluator", pg.detail)
    check(read_back.subject == "Re: " + packet2_subject and "Here is what we understood" in read_back.text_body and "C1: CIS 210 Data Structures -> APPROVE CAS CS 112 (4 BU credits)" in read_back.text_body
          and "Reply CONFIRM to make this final" in read_back.text_body and "Nothing is final until you confirm" in read_back.text_body and "ELECTIVE" not in read_back.text_body and "C9" not in read_back.text_body,
          "PG. 6.5 the read-back lists exactly what was understood (quoted text of the packet is ignored) and asks for CONFIRM", read_back.text_body)
    prop = dec_repo.get(p2_id, "proposed")
    check(len(prop) == 1 and prop[0].action == "Approve" and prop[0].bu_course == "CAS CS 112" and prop[0].source == "regex" and len(dec_repo.get(p2_id, "confirmed")) == 0
          and status(mc1, "CIS 210") == "WITH_EVALUATOR",
          "PG. 6.5 nothing is final yet: the course is still WITH_EVALUATOR and the decision is only proposed")

    # a correction replaces the line; bad lines are explained and change nothing
    reply("ph1", "C1: ELECTIVE 4")
    prop = dec_repo.get(p2_id, "proposed")
    check(len(prop) == 1 and prop[0].action == "Elective" and prop[0].credits == 4 and "ELECTIVE credit, 4 credits, no BU equivalent" in gateway.sent[-1].text_body,
          "PH. 6.3 a corrected line replaces the earlier proposal (the older one is superseded) and is read back")
    reply("ph2", "C9: APPROVE CAS CS 112\nC1: APPROVE CAS CS 320\nC1: ELECTIVE 9\nC1: APPROVE CAS XX 999\nC1: MAYBE later")
    bad = gateway.sent[-1].text_body
    check("there is no C9 in this packet" in bad and "CAS CS 320 can only be taken at BU" in bad and "9 elective credits is more than the 4 BU credits" in bad and '"CAS XX 999" is not a BU course' in bad
          and 'Could not read: "C1: MAYBE later"' in bad and one(dec_repo.get(p2_id, "proposed")).action == "Elective",
          "PH. 6.3 wrong lines (no such item, a BU-only course, too many credits, an unknown course, an unknown word) are explained and change nothing", bad)

    # free text: the interpreter reads it, and the read-back says so
    reply("pi", "Looks fine to me, go ahead with 112.")
    prop = dec_repo.get(p2_id, "proposed")
    check(len(prop) == 1 and prop[0].action == "Approve" and prop[0].bu_course == "CAS CS 112" and prop[0].source == "llm" and "We read your reply as free text" in gateway.sent[-1].text_body,
          "PI. 6.3 a free-text reply is interpreted, marked as such, and read back for confirmation")
    sent_before_junk = len(gateway.sent)
    reply("pi2", "Thanks, will think about it.")
    check(len(gateway.sent) == sent_before_junk + 1 and "We could not find a decision in your reply" in gateway.sent[-1].text_body
          and "C1: CIS 210 Data Structures -> APPROVE CAS CS 112" in gateway.sent[-1].text_body and one(dec_repo.get(p2_id, "proposed")).action == "Approve",
          "PI. 6.3 a reply with no decision is told so, shows the proposal that still stands, and changes nothing")

    # CONFIRM makes it final
    sent_before_confirm = len(gateway.sent)
    approvals_before = scalar_int("SELECT COUNT(*) FROM equivalency_official")
    pj = reply("pj", "CONFIRM")
    final_mail = gateway.sent[-1]
    check(pj.status.name == "Processed" and last_move() == "BU-Transfer/07-Ready-to-Post" and len(gateway.sent) == sent_before_confirm + 2,
          "PJ. 6.5 only CONFIRM moves the case on: the reply goes to 07-Ready-to-Post (this case has nothing else open); the evaluator gets the recorded note and the student a status update", pj.detail)
    final_row = one(r for r in courses.get_for_matching(mc1) if r.code == "CIS 210")
    check(final_row.status == "APPROVED" and final_row.bu_course == "CAS CS 112" and final_row.match_source == "evaluator" and case_status(mc1) == "READY_TO_POST"
          and len(dec_repo.get(p2_id, "confirmed")) == 1 and packet_repo.get(p2_id).status == "decided",
          "PJ. 6.5 the course is APPROVED as CAS CS 112, the case READY_TO_POST, the decision confirmed and the packet decided")
    check("These decisions are now recorded" in final_mail.text_body and "C1: CIS 210 Data Structures -> APPROVE CAS CS 112" in final_mail.text_body and "standing BU decision" in final_mail.text_body
          and "Credit Evaluation staff will post the credit" in final_mail.text_body, "PJ. 6.5 the evaluator gets a final note that says what was recorded and what happens next", final_mail.text_body)
    check(scalar_int("SELECT COUNT(*) FROM equivalency_official") == approvals_before + 1
          and scalar_int("SELECT COUNT(*) FROM equivalency_official WHERE code_normalised = 'CIS 210' AND bu_course = 'CAS CS 112' AND credits = 4 AND approved_by = @e AND scope = 'reusable' AND status = 'active'", e=eval_email) == 1,
          "PK. 6.5 the approval is stored as a reusable BU decision for that school, course and credits")

    # the payoff: another student with the same course is matched at once, no syllabus is requested, nobody is asked
    sent_before_reuse = len(gateway.sent)
    reuse = submit(tmp_e, "reuse", pdf("lakeshore_case.pdf"))
    reuse_rows = courses.get_for_matching(reuse.result.case_id)
    check(all(r.status == "MATCHED" for r in reuse_rows) and one(r for r in reuse_rows if r.code == "CIS 210").bu_course == "CAS CS 112" and len(gateway.sent) == sent_before_reuse + 2
          and case_status(reuse.result.case_id) == "READY_TO_POST" and last_move() == "BU-Transfer/07-Ready-to-Post",
          "PK. 6.5 + 4.1 the next student with CIS 210 gets CAS CS 112 applied automatically: no syllabus request, no evaluator, case READY_TO_POST; they get the receipt and the status update (and the email is filed in 07)",
          ", ".join(f"{r.code}={r.status}" for r in reuse_rows))

    # the standing decision is removed again so the later scenarios (which need CIS 210 to be undecided) are not changed by it
    conn.execute("DELETE FROM equivalency_official WHERE approved_by = @e", {"e": eval_email})

    # a decided packet accepts no further replies (a replayed CONFIRM is quarantined)
    replay = reply("pl", "CONFIRM")
    check(replay.decision.rule == "R3" and replay.status.name == "Processed" and "already confirmed" in gateway.sent[-1].text_body and status(mc1, "CIS 210") == "APPROVED",
          "PL. 6.2 a replayed CONFIRM on a decided packet is answered ('already confirmed') and changes nothing", replay.detail)

    # INFO: the question goes to the student; DENY: no credit. Each on a case of its own.
    def dispatch(case_id: str) -> str:
        reset_to_proposed(case_id)
        packet_stage.run_for_case(case_id)
        return gateway.sent[-1].subject

    info_subject = dispatch(mc2)
    processor.process(msg(eval_email, "Re: " + info_subject, "pm1", body="C1: INFO Does the course include a laboratory?"))
    info_confirm = processor.process(msg(eval_email, "Re: " + info_subject, "pm2", body="confirm"))
    question = next(x for x in gateway.sent if x.to == tmp_g and "has a question about" in x.text_body)
    check("Does the course include a laboratory?" in question.text_body and "CIS 210" in question.text_body and question.subject == thread(mc2)
          and status(mc2, "CIS 210") == "INFO_REQUESTED" and case_status(mc2) == "AWAITING_STUDENT" and last_move() == "BU-Transfer/06-Decision-Received",
          "PM. 6.5 INFO: the evaluator's question is sent to the student in the case thread, the course is INFO_REQUESTED, the case AWAITING_STUDENT", info_confirm.detail)

    # PM2. the student answers the question in a plain text reply (no attachment, so the router calls it a question about the case)
    conn.execute("UPDATE evaluators SET active = TRUE WHERE email = @e", {"e": eval_email})
    sent_before_answer = len(gateway.sent)
    answer = processor.process(msg(tmp_g, subj(mc2), "pm3", body="Yes, the course has a 3 hour laboratory every week.\n\n> Does the course include a laboratory?"))
    answer_mails = gateway.sent[sent_before_answer:]
    thanks = next((x for x in answer_mails if x.to == tmp_g), None)
    v2 = next((x for x in answer_mails if x.to == eval_email), None)
    check(answer.decision.rule == "R9" and answer.status.name == "Processed" and last_move() == "BU-Transfer/05-With-Evaluator"
          and thanks is not None and "passed your answer about CIS 210" in thanks.text_body and thanks.subject == thread(mc2)
          and status(mc2, "CIS 210") == "WITH_EVALUATOR" and case_status(mc2) == "WITH_EVALUATOR",
          "PM2. 6.5 the student's text answer to an INFO question is accepted (not left as an unhandled question): thanked, and the course goes back to the evaluator", answer.detail)
    mc2_packets = packet_repo.get_by_case(mc2)
    check(v2 is not None and "[DEC-" in v2.subject and 'The student answered your question: "Yes, the course has a 3 hour laboratory every week."' in v2.text_body
          and 'Does the course include a laboratory?"' not in v2.text_body and len(mc2_packets) == 2 and sum(1 for x in mc2_packets if x.status == "open") == 1,
          "PM2. 6.1 a NEW packet (older ones superseded) shows the evaluator the student's answer, and not the quoted question", v2.text_body if v2 else None)
    processor.process(msg(eval_email, "Re: " + v2.subject, "pm4", body="C1: APPROVE CAS CS 112"))
    processor.process(msg(eval_email, "Re: " + v2.subject, "pm5", body="CONFIRM"))
    check(status(mc2, "CIS 210") == "APPROVED" and case_status(mc2) == "READY_TO_POST", "PM2. 6.5 after the answer the evaluator decides, and the case reaches READY_TO_POST")
    conn.execute("DELETE FROM equivalency_official WHERE approved_by LIKE 'intaketest-%'")

    mc_deny = submit(tmp_h, "deny-case", pdf("lakeshore_case.pdf")).result.case_id
    processor.process(msg(tmp_h, subj(mc_deny), "mdn", [MailAttachment("CIS 210.pdf", "application/pdf", syllabus_bytes)]))
    courses.set_status(one(r for r in courses.get_for_matching(mc_deny) if r.code == "CIS 210").course_id, "SYLLABUS_RECEIVED")
    stage2.run_for_case(mc_deny)
    deny_subject = dispatch(mc_deny)
    processor.process(msg(eval_email, "Re: " + deny_subject, "pn1", body="C1: DENY  reason: no laboratory component"))
    check("NO CREDIT (reason: no laboratory component)" in gateway.sent[-1].text_body, "PN. 6.3 DENY with a reason is read back")
    processor.process(msg(eval_email, "Re: " + deny_subject, "pn2", body="Confirm."))
    check(status(mc_deny, "CIS 210") == "DENIED" and case_status(mc_deny) == "READY_TO_POST"
          and scalar_int("SELECT COUNT(*) FROM equivalency_official WHERE approved_by = @e", e=eval_email) == 0,
          "PN. 6.5 a confirmed DENY: the course is DENIED, nothing is stored as a reusable decision")

    # QA-QJ. more cases of the evaluator loop: a packet with two courses, two evaluators, two departments, and replies that must not work
    cs12_bytes = (syllabus_dir / "CS 12.pdf").read_bytes()
    bio_bytes = (syllabus_dir / "BIOL 220.pdf").read_bytes()

    def say(frm: str, subject: str, suffix: str, text: str):
        return processor.process(msg(frm, "Re: " + subject, suffix, body=text))

    def receive(case_id: str, student: str, suffix: str, *syllabi: tuple[str, bytes]) -> None:
        processor.process(msg(student, subj(case_id), suffix, [MailAttachment(n, "application/pdf", b) for n, b in syllabi]))   # the processor's own matching has no model and fails
        for r in [r for r in courses.get_for_matching(case_id) if any(n.startswith(r.code) for n, _ in syllabi)]:
            courses.set_status(r.course_id, "SYLLABUS_RECEIVED")
        conn.execute("DELETE FROM match_cache")
        stage2.run_for_case(case_id)

    # one packet with two courses; a CONFIRM before anything is proposed; a partial confirm; the rest later
    qa = submit(tmp_a, "multi", pdf("lakeshore_case.pdf"), pdf("harbor_case.pdf")).result.case_id
    receive(qa, tmp_a, "qa1", ("CIS 210.pdf", syllabus_bytes), ("CS 12.pdf", cs12_bytes))
    packet_stage.run_for_case(qa)
    multi = gateway.sent[-1]
    multi_subject = multi.subject
    i1, i2 = multi.text_body.find("C1: CIS 210 Data Structures"), multi.text_body.find("C2: CS 12 Introduction to Programming")
    check(multi.to == eval_email and "(2 courses)" in multi.subject and "2 courses are waiting" in multi.text_body and i1 >= 0 and i2 >= 0 and i1 < i2
          and "ELECTIVE (no close BU course)" in multi.text_body and "2.66 BU credits" in multi.text_body,
          "QA. 6.1 two courses from two transcripts go in ONE packet, in a stable order (the Lakeshore course is C1, the Harbor one C2)", multi.subject)
    say(eval_email, multi_subject, "qa2", "CONFIRM")
    check("There is nothing waiting for confirmation." in gateway.sent[-1].text_body and "C1: CIS 210" in gateway.sent[-1].text_body and "C2: CS 12" in gateway.sent[-1].text_body
          and status(qa, "CIS 210") == "WITH_EVALUATOR", "QB. 6.5 CONFIRM before anything was proposed changes nothing and says what is still waiting")
    say(eval_email, multi_subject, "qa3", "C1: APPROVE CAS CS 112")
    check("Still waiting for your decision on:" in gateway.sent[-1].text_body and "C2: CS 12 Introduction to Programming" in gateway.sent[-1].text_body,
          "QB. 6.5 the read-back also lists the course that has no decision yet")
    partial = say(eval_email, multi_subject, "qa4", "CONFIRM")
    qa_packet = packet_repo.get_by_case(qa)[-1]
    check(status(qa, "CIS 210") == "APPROVED" and status(qa, "CS 12") == "WITH_EVALUATOR" and case_status(qa) == "DECISION_RECEIVED" and last_move() == "BU-Transfer/06-Decision-Received"
          and packet_repo.get(qa_packet.packet_id).status == "open" and "Still waiting for your decision on:" in gateway.sent[-1].text_body and "C2: CS 12" in gateway.sent[-1].text_body,
          "QC. 6.5 a partial CONFIRM applies C1 only: C2 stays WITH_EVALUATOR, the case is DECISION_RECEIVED (06), the packet stays open, and the final note lists what is still waiting", partial.detail)
    say(eval_email, multi_subject, "qa5", "C2: ELECTIVE")
    check("ELECTIVE credit, 2.66 credits, no BU equivalent" in gateway.sent[-1].text_body, "QC. 6.3 ELECTIVE with no number means the credits the course earns (2.66 for the quarter course)")
    say(eval_email, multi_subject, "qa6", "confirm")
    check(status(qa, "CS 12") == "ELECTIVE" and case_status(qa) == "READY_TO_POST" and last_move() == "BU-Transfer/07-Ready-to-Post" and packet_repo.get(qa_packet.packet_id).status == "decided",
          "QC. 6.5 the second CONFIRM completes the case: READY_TO_POST (07) and the packet is decided")

    # two evaluators in one department: the first confirmed decision wins, the second is told
    eval_email2 = f"{key}-evaluator2@test.invalid"
    conn.execute("INSERT INTO evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Second Evaluator', @e)", {"e": eval_email2})
    qd = submit(tmp_b, "two-eval", pdf("lakeshore_case.pdf")).result.case_id
    receive(qd, tmp_b, "qd1", ("CIS 210.pdf", syllabus_bytes))
    conn.execute("DELETE FROM equivalency_official WHERE approved_by LIKE 'intaketest-%'")   # the approval of QA must not apply here
    packet_stage.run_for_case(qd)
    two_mails = gateway.sent[-2:]
    mail1 = one(x for x in two_mails if x.to == eval_email)
    mail2 = one(x for x in two_mails if x.to == eval_email2)
    token1 = re.search(r"DEC-[^\]]+", mail1.subject).group(0)
    token2 = re.search(r"DEC-[^\]]+", mail2.subject).group(0)
    check(sorted(x.to for x in two_mails) == sorted([eval_email, eval_email2]) and token1 != token2 and len(packet_repo.get_by_case(qd)) == 2,
          "QD. 6.1 every active evaluator of the department gets their own packet with their own token")
    swap = say(eval_email2, mail1.subject, "qd2", "C1: DENY reason: not mine")
    check(swap.decision.rule == "R3b" and last_move() == "BU-Transfer/99-Quarantine",
          "QE. 6.2 an evaluator using the OTHER evaluator's token is quarantined (the token is bound to its recipient)", swap.decision.rule)
    say(eval_email, mail1.subject, "qd3", "C1: APPROVE CAS CS 112")
    say(eval_email, mail1.subject, "qd4", "CONFIRM")
    say(eval_email2, mail2.subject, "qd5", "C1: DENY reason: no laboratory")
    say(eval_email2, mail2.subject, "qd6", "CONFIRM")
    check(status(qd, "CIS 210") == "APPROVED" and gateway.sent[-1].to == eval_email2 and "was already decided by someone else" in gateway.sent[-1].text_body and case_status(qd) == "READY_TO_POST"
          and scalar_int("SELECT COUNT(*) FROM evaluator_decisions WHERE status = 'confirmed' AND packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id = @qd)", qd=qd) == 2,
          "QF. 6.5 the second evaluator's later decision is recorded but not applied: the course stays APPROVED, and the second evaluator is told", gateway.sent[-1].text_body)
    conn.execute("DELETE FROM evaluators WHERE email = @e", {"e": eval_email2})

    # two departments: the case is ready only when BOTH have confirmed
    conn.execute("DELETE FROM equivalency_official WHERE approved_by LIKE 'intaketest-%'")
    # a fresh Computer Science evaluator for the rest of the run: the earlier address has used up its 30 emails an hour
    eval_c = f"{key}-evaluator-c@test.invalid"
    conn.execute("UPDATE evaluators SET active = FALSE WHERE department = 'Computer Science'")
    conn.execute("INSERT INTO evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Third Evaluator', @e)", {"e": eval_c})
    bio_email = f"{key}-evaluator-bio@test.invalid"
    conn.execute("UPDATE evaluators SET active = FALSE WHERE department = 'Biology'")   # restored at the end
    conn.execute("INSERT INTO evaluators (department, name, email) VALUES ('Biology', 'Dr. Bio Evaluator', @e)", {"e": bio_email})
    qg = submit(tmp_c, "multi-dept", pdf("lakeshore_bio.pdf")).result.case_id
    receive(qg, tmp_c, "qg1", ("CIS 210.pdf", syllabus_bytes), ("BIOL 220.pdf", bio_bytes))
    packet_stage.run_for_case(qg)
    dept_mails = gateway.sent[-2:]
    cs_mail = next((x for x in dept_mails if x.to == eval_c), None)
    bio_mail = next((x for x in dept_mails if x.to == bio_email), None)
    check(cs_mail is not None and bio_mail is not None and "Computer Science" in cs_mail.subject and "Biology" in bio_mail.subject and "CIS 210" in cs_mail.text_body and "BIOL 220" not in cs_mail.text_body
          and "BIOL 220" in bio_mail.text_body and "CIS 210" not in bio_mail.text_body and "APPROVE CAS BI 108" in bio_mail.text_body,
          "QG. 6.1 courses go to the department that owns the BU course: CIS 210 to Computer Science, BIOL 220 to Biology, each in its own packet", " / ".join(f"{x.to} {x.subject}" for x in dept_mails))
    say(eval_c, cs_mail.subject, "qg2", "C1: APPROVE CAS CS 112")
    say(eval_c, cs_mail.subject, "qg3", "CONFIRM")
    check(status(qg, "CIS 210") == "APPROVED" and status(qg, "BIOL 220") == "WITH_EVALUATOR" and case_status(qg) == "DECISION_RECEIVED" and last_move() == "BU-Transfer/06-Decision-Received",
          "QH. 6.5 when only one department has confirmed, the case is NOT ready: DECISION_RECEIVED while Biology is still deciding")
    say(bio_email, bio_mail.subject, "qg4", "C1: APPROVE CAS BI 108")
    say(bio_email, bio_mail.subject, "qg5", "CONFIRM")
    check(status(qg, "BIOL 220") == "APPROVED" and case_status(qg) == "READY_TO_POST" and last_move() == "BU-Transfer/07-Ready-to-Post", "QH. 6.5 once Biology confirms too, the case is READY_TO_POST")

    # replies that must not work
    late = say(eval_c, cs_mail.subject, "qg6", "C1: APPROVE CAS CS 111")
    check(late.decision.rule == "R3" and late.status.name == "Processed" and last_move() == "BU-Transfer/90-Evaluator-Replies" and "already confirmed" in gateway.sent[-1].text_body,
          "QI. 6.2 a genuine late reply to a decided packet is answered, not applied", late.detail)
    check(status(qg, "CIS 210") == "APPROVED" and one(r for r in courses.get_for_matching(qg) if r.code == "CIS 210").bu_course == "CAS CS 112",
          "QI. 6.2 and the decision that was already confirmed did not change")
    attachment_only = processor.process(msg(eval_c, "Re: " + dept_mails[0].subject, "qg7", [pdf("something.pdf")], body=""))
    check(attachment_only.decision.rule == "R3" and attachment_only.status.name == "Processed" and "already confirmed" in gateway.sent[-1].text_body and status(qg, "CIS 210") == "APPROVED",
          "QJ. 6.2 an evaluator mail with an attachment to a decided packet is answered the same way and changes nothing", attachment_only.detail)
    conn.execute("DELETE FROM equivalency_official WHERE approved_by LIKE 'intaketest-%'")   # later scenarios need CIS 210 to be undecided

    # QK-QL. INFO answered with a file; an answer with nothing in it; a question when nobody waits for an answer
    qk = submit(tmp_a, "info-file", pdf("lakeshore_case.pdf")).result.case_id
    receive(qk, tmp_a, "qk1", ("CIS 210.pdf", syllabus_bytes))
    packet_stage.run_for_case(qk)
    qk_subject = gateway.sent[-1].subject
    say(eval_c, qk_subject, "qk2", "C1: INFO Please send the laboratory manual")
    say(eval_c, qk_subject, "qk3", "confirm")
    check(status(qk, "CIS 210") == "INFO_REQUESTED", "QK. 6.5 INFO on a second case: the course waits for the student")
    empty_answer = processor.process(msg(tmp_a, subj(qk), "qk4", body="\n> Please send the laboratory manual"))
    check(status(qk, "CIS 210") == "INFO_REQUESTED" and empty_answer.status.name == "Processed" and last_move() == "BU-Transfer/98-Human-Review",
          "QK. 6.5 a reply that contains only the quoted question is not an answer: nothing changes and a person looks at it", empty_answer.detail)
    sent_before_file = len(gateway.sent)
    file_answer = processor.process(msg(tmp_a, subj(qk), "qk5", [MailAttachment("lab manual.pdf", "application/pdf", c.file_bytes("lab manual", 9000))], body="Here is the lab manual."))
    file_mails = gateway.sent[sent_before_file:]
    with_file = next((x for x in file_mails if x.to == eval_c), None)
    check(file_answer.status.name == "Processed" and status(qk, "CIS 210") == "WITH_EVALUATOR" and with_file is not None and any(a.file_name == "lab manual.pdf" for a in (with_file.attachments or []))
          and "Here is the lab manual." in with_file.text_body and any(x.to == tmp_a and "passed your answer" in x.text_body for x in file_mails),
          "QK. 6.5 an answer with a file: the file is kept as the answer (not reviewed as a new transcript) and goes to the evaluator attached to the new packet", file_answer.detail)
    sent_before_question = len(gateway.sent)
    no_one = processor.process(msg(tmp_a, subj(qa), "ql1", body="How long will this take?"))
    asked_list = gateway.sent[sent_before_question:]
    asked = asked_list[0] if len(asked_list) == 1 else None
    check(no_one.status.name == "Processed" and no_one.decision.rule == "R9" and asked is not None and asked.to == tmp_a and "Here is where your transfer credit stands" in asked.text_body
          and "All 5 courses decided" in asked.text_body and last_move() == "BU-Transfer/07-Ready-to-Post",
          "QL. 7.1 a student's question about their case is answered with the status update, even when nothing changed, and filed by the case status", no_one.detail)

    # ST. 7.1 the status update the student received while the cases above went through
    first_decision = next(x for x in gateway.sent if x.to == tmp_a and "A BU faculty member has made a decision" in x.text_body and qa in x.text_body)
    check("4 of 5 courses decided" in first_decision.text_body and "Secured so far: 16 BU credits" in first_decision.text_body
          and "CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112 Introduction to Computer Science 2, 4 credits" in first_decision.text_body
          and "Still in review" in first_decision.text_body and "CS 12 Introduction to Programming: with a BU faculty member" in first_decision.text_body
          and "Deadline to finish all transfers:" in first_decision.text_body and "do not earn BU Hub units" in first_decision.text_body
          and "not an official degree audit" in first_decision.text_body and first_decision.subject == thread(qa),
          "ST. 7.1 after a partial CONFIRM the student gets a status update: 4 of 5 decided, credit secured, what is still with the faculty, the deadline and the Hub note, in the case thread",
          first_decision.text_body)
    last_decision = [x for x in gateway.sent if x.to == tmp_a and "A BU faculty member has made a decision" in x.text_body and qa in x.text_body][-1]
    check("All 5 courses decided" in last_decision.text_body and "Secured so far: 18.66 BU credits" in last_decision.text_body
          and "CS 12 Introduction to Programming (Harbor College) -> elective credit, 2.66 credits" in last_decision.text_body and "Still in review" not in last_decision.text_body,
          "ST. 7.1 after the last CONFIRM: all 5 decided, 18.66 credits (the quarter course as 2.66 elective credit), nothing left in review")
    check("CAS CS 320, CAS CS 332, CAS CS 350 must be taken at BU" in last_decision.text_body
          and "CAS CS 112 Introduction to Computer Science 2 (Core (Group A)): satisfied by transfer credit" in last_decision.text_body,
          "ST. 7.1 the degree block shows which requirement CIS 210 satisfies and which courses must be taken at BU")
    sent_before_same = len(gateway.sent)
    repeat_news = status_stage.send(qa, "decision", False)
    check(not repeat_news.sent and "already has this news" in repeat_news.summary and len(gateway.sent) == sent_before_same, "ST. 7.1 the same news is never sent twice")
    check(not any(x.to == tmp_a and "question about CIS 210" in x.text_body and "Secured so far" in x.text_body for x in gateway.sent),
          "ST. 7.1 an INFO question goes to the student on its own, without a status update next to it")

    # SP. 7.2 the posting-ready list, for this test's cases only
    staff_email = f"{key}-staff@test.invalid"
    conn.execute("UPDATE rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", {"v": staff_email})
    ours = [qa, qd]
    preview = posting_stage.run(force=True, preview=True, only_cases=ours)
    csv_lines = [ln for ln in re.split(r"\r?\n", preview.csv or "") if ln]
    check(preview.cases == 2 and preview.rows == 9 and len(csv_lines) == 10 and csv_lines[0] == CSV_HEADER,
          "SP. 7.2 the posting list has one row per course that earns credit (5 + 4), with the agreed columns", " | ".join(csv_lines[:3]))
    check(any(",CIS 210,Data Structures," in ln and ",CAS CS 112," in ln and ",4.00,T," in ln and eval_email in ln and ln.endswith("evaluator decision") for ln in csv_lines)
          and any(",CS 12," in ln and ",ELECTIVE," in ln and ",2.66,T," in ln for ln in csv_lines)
          and any(",MATH 151," in ln and ",CAS MA 123," in ln and ",T," in ln and "standing BU decision" in ln for ln in csv_lines),
          "SP. 7.2 an approval names the evaluator, an elective says ELECTIVE with its credits, a course matched by an earlier BU decision says so, and every grade is T", preview.csv)
    check(all(case_status(x) == "READY_TO_POST" for x in ours), "SP. 7.2 a preview changes nothing")
    sent_before_list = len(gateway.sent)
    listing = posting_stage.run(force=True, preview=False, only_cases=ours)
    list_mail = gateway.sent[-1]
    csv_atts = list(list_mail.attachments or [])
    check(listing.cases == 2 and listing.rows == 9 and len(gateway.sent) == sent_before_list + 1 and list_mail.to == staff_email
          and list_mail.subject == "Posting-ready transfer credit: 9 courses for 2 cases" and ("POSTED " + qa) in list_mail.text_body
          and len(csv_atts) == 1 and csv_atts[0].content_type == "text/csv" and csv_atts[0].file_name.endswith(".csv") and b"CAS CS 112" in csv_atts[0].content,
          "SP. 7.2 one email to the staff address with the CSV attached, naming each case and how to answer (POSTED <case id>)", list_mail.subject)
    check(all(case_status(x) == "POSTING_SENT" for x in ours) and scalar_int("SELECT COUNT(*) FROM posting_items WHERE case_id IN @ours", ours=ours) == 9,
          "SP. 7.2 the cases are marked POSTING_SENT and every posted course is recorded, so nothing is listed twice")
    check("nothing is waiting" in posting_stage.run(force=True, preview=False, only_cases=ours).summary and "sent to" not in posting_stage.run(force=False, preview=False, only_cases=[qg]).summary,
          "SP. 7.2 a second run finds nothing new, and the automatic run does not send another list within the day")

    # CL. 7.3 closing
    sent_before_close = len(gateway.sent)
    close_reply = processor.process(msg(staff_email, "Re: " + list_mail.subject, "cl1", body=f"POSTED {qa}\nposted {qd}\nPOSTED BU-TC-2026-9999\n\n> POSTED {qg}"))
    check(close_reply.decision.rule == "R11" and close_reply.status.name == "Processed" and last_move() == "BU-Transfer/08-Closed"
          and case_status(qa) == "CLOSED" and case_status(qd) == "CLOSED" and case_status(qg) == "READY_TO_POST" and "no such case" in close_reply.detail,
          "CL. 7.3 POSTED lines from staff close those cases (quoted text and unknown cases are ignored) and the reply is filed in 08-Closed", close_reply.detail)
    closed_mail = next(x for x in gateway.sent[sent_before_close:] if x.to == tmp_a)
    check(len(gateway.sent) == sent_before_close + 2 and f"Your transfer credit case {qa} is complete." in closed_mail.text_body and "Posted to your record: 18.66 BU credits" in closed_mail.text_body
          and closed_mail.subject == thread(qa) and "CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112" in closed_mail.text_body,
          "CL. 7.3 each student gets a closing email in their case thread with what was posted", closed_mail.text_body)
    forged_close = processor.process(msg(tmp_c, "POSTED " + qg, "cl2", body=f"POSTED {qg}"))
    evaluator_close = processor.process(msg(eval_c, "Re: " + list_mail.subject, "cl3", body=f"POSTED {qg}"))
    check(forged_close.decision.rule == "R11b" and evaluator_close.decision.rule == "R11b" and last_move() == "BU-Transfer/99-Quarantine" and case_status(qg) == "READY_TO_POST",
          "CL. 7.3 POSTED from a student or an evaluator is quarantined (R11b): only the staff address can close a case", f"{forged_close.decision.rule} {evaluator_close.decision.rule}")
    not_ready = processor.process(msg(staff_email, "Re: " + list_mail.subject, "cl4", body=f"POSTED {qk}"))
    check("not waiting to be posted" in not_ready.detail and case_status(qk) != "CLOSED", "CL. 7.3 POSTED for a case that is not ready is refused with a reason and changes nothing", not_ready.detail)
    posted2 = processor.process(msg(staff_email, "Re: " + list_mail.subject, "cl5", body=f"POSTED {qa}"))
    check("not waiting to be posted (status CLOSED)" in posted2.detail, "CL. 7.3 a repeated POSTED does nothing and sends nothing", posted2.detail)

    # a case where every course is denied has nothing to post: it closes at once
    qm = submit(tmp_c, "all-denied", pdf("lakeshore_groupc.pdf")).result.case_id
    receive(qm, tmp_c, "qm1", ("CIS 350.pdf", syllabus_bytes))
    packet_stage.run_for_case(qm)
    qm_subject = gateway.sent[-1].subject
    say(eval_c, qm_subject, "qm2", "C1: DENY reason: the course is not equivalent to a BU course")
    sent_before_deny = len(gateway.sent)
    say(eval_c, qm_subject, "qm3", "CONFIRM")
    deny_status = next(x for x in gateway.sent[sent_before_deny:] if x.to == tmp_c)
    check(case_status(qm) == "READY_TO_POST" and "Not accepted" in deny_status.text_body and "did not approve credit (the course is not equivalent to a BU course)" in deny_status.text_body
          and "Secured so far" not in deny_status.text_body, "ST. 7.1 a denied course is shown under 'Not accepted' with the evaluator's reason", deny_status.text_body)
    sent_before_auto = len(gateway.sent)
    auto = posting_stage.run(force=True, preview=False, only_cases=[qm])
    auto_sent = gateway.sent[sent_before_auto:]
    auto_closed = auto_sent[0] if len(auto_sent) == 1 else None
    check(case_status(qm) == "CLOSED" and "closed" in auto.summary and auto_closed is not None and auto_closed.to == tmp_c and "is complete" in auto_closed.text_body
          and "Not accepted" in auto_closed.text_body and "Posted to your record" not in auto_closed.text_body,
          "CL. 7.3 a case with nothing to post (everything denied) is closed at once, the student is told, and no list goes to staff", auto.summary)
    conn.execute("UPDATE rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", {"v": c.staff_before})

    # the checks run on every use: a model that names a BU-only course, or invents a quote, cannot get through
    canned.mode = "bad"
    mc3 = submit(tmp_h, "match-3", pdf("lakeshore_case.pdf")).result.case_id
    conn.execute("DELETE FROM match_cache")   # the processor's own run must not find an earlier answer
    processor.process(msg(tmp_h, subj(mc3), "mc", [MailAttachment("CIS 210.pdf", "application/pdf", syllabus_bytes)]))
    courses.set_status(one(r for r in courses.get_for_matching(mc3) if r.code == "CIS 210").course_id, "SYLLABUS_RECEIVED")
    stage2.run_for_case(mc3)
    rec3 = one(match_repo.get_by_case(mc3))
    check(rec3.kind == "Elective" and rec3.bu_course is None and rec3.confidence == "Low" and "was not offered" in rec3.decision_json,
          "MC. 5.4 a model answer that names a BU-only course and invents its quotes is downgraded to a Low-confidence elective", f"{rec3.kind} {rec3.bu_course}")

    # a failing model leaves the course waiting, and the sweep picks it up later
    canned.mode = "down"
    mc4 = submit(tmp_i, "match-4", pdf("lakeshore_case.pdf")).result.case_id
    conn.execute("DELETE FROM match_cache")   # the processor's own run must not find an earlier answer
    processor.process(msg(tmp_i, subj(mc4), "md", [MailAttachment("CIS 210.pdf", "application/pdf", syllabus_bytes)]))
    courses.set_status(one(r for r in courses.get_for_matching(mc4) if r.code == "CIS 210").course_id, "SYLLABUS_RECEIVED")
    run4 = stage2.run_for_case(mc4)
    check(status(mc4, "CIS 210") == "SYLLABUS_RECEIVED" and len(match_repo.get_by_case(mc4)) == 0 and run4.matched == 0,
          "MD. 5.x when the model is down the course stays SYLLABUS_RECEIVED with no recommendation, to be retried by the sweep",
          f"{run4.summary} / status {status(mc4, 'CIS 210')} / records {len(match_repo.get_by_case(mc4))}")
    canned.mode = "good"
    sweep = stage2.run_pending([mc4])
    check(mc4 in sweep and len(match_repo.get_by_case(mc4)) == 1, "MD. 5.x the sweep finds it and makes the recommendation once the model is back", sweep)
    conn.execute("DELETE FROM match_cache")

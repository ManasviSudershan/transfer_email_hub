"""Port of AlertsTest.cs. Integration test for the staff alerts (T13) and the evaluator reminders (T14) against the real database tables, with a recording
stand-in for the mailbox (nothing is sent) and temporary rows with .invalid addresses that are removed at the end. staff.posting_email is pointed at a
throwaway address while the test runs and put back afterwards. Run with: --alerts-test"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from transfer_agent.domain.clock import OffsetClock
from transfer_agent.domain.decisions import decision_token
from transfer_agent.domain.routing import subject_tags
from transfer_agent.data.repositories.alert_repositories import PacketReminderRepository, StaffAlertRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.cli.diagnostics._common import Checker, attr, decision_options, exit_code, hmac_key_bytes, load, short_tag
from transfer_agent.cli.diagnostics.intake_test import RecordingGateway

OWN = "bu.transfer.intake@gmail.com"


def run_checks(factory: Any, schema: Any) -> bool:
    t = Checker()
    check = t.check

    schema.apply()
    tag = short_tag()
    student_id = "UTESTAL1"
    case_wait, case_review = f"BU-TC-9999-W{tag}", f"BU-TC-9999-R{tag}"
    staff, evaluator = f"{tag}-staff@test.invalid", f"{tag}-evaluator@test.invalid"
    staff_before = factory.scalar("SELECT value FROM rule_settings WHERE setting_key = 'staff.posting_email'") or ""
    alert_before = factory.scalar("SELECT value FROM rule_settings WHERE setting_key = 'staff.alert_email'") or ""

    gateway = RecordingGateway()
    guarded = load("GuardedMailSender", "transfer_agent.infrastructure.guarded_mail_sender")(gateway, OutboundLogRepository(factory), MailOptions(user=OWN))
    templates = EmailTemplateRepository(factory)
    rules = RulesConfigRepository(factory)
    alert_repo = StaffAlertRepository(factory)
    packet_repo = PacketReminderRepository(factory)
    alerts = load("StaffAlerts", "transfer_agent.application.staff_alerts")(alert_repo, rules, StatusFolderRepository(factory), templates, guarded, gateway)
    decision = decision_options("alerts-test-key-0123456789abcdef")
    reminders_cls = load("EvaluatorReminders", "transfer_agent.application.evaluator_reminders")

    def reminders(days: float) -> Any:
        return reminders_cls(packet_repo, rules, templates, guarded, alerts, decision, OffsetClock(timedelta(days=days)))

    try:
        factory.execute("UPDATE rule_settings SET value = @staff WHERE setting_key = 'staff.posting_email'", {"staff": staff})
        factory.execute("UPDATE rule_settings SET value = '' WHERE setting_key = 'staff.alert_email'")
        factory.execute("INSERT INTO students (bu_id, name, email, program, start_term) VALUES (@studentId, 'Alert Tester', @mail, 'Computer Science', 'Fall 2026')",
                        {"studentId": student_id, "mail": f"{tag}-student@test.invalid"})
        factory.execute("INSERT INTO cases (case_id, bu_id, status, thread_subject) VALUES (@caseWait, @studentId, 'WITH_EVALUATOR', 'alerts test'), "
                        "(@caseReview, @studentId, 'HUMAN_REVIEW', 'alerts test')", {"caseWait": case_wait, "caseReview": case_review, "studentId": student_id})
        doc_id = int(factory.scalar("INSERT INTO documents (case_id, message_id, file_name, size_bytes, sha256, status) "
                                    "VALUES (@caseWait, @mid, 'x.pdf', 1, @sha, 'stored') RETURNING doc_id", {"caseWait": case_wait, "mid": f"{tag}@test.invalid", "sha": "a" * 64}))
        course_id = int(factory.scalar("INSERT INTO courses (case_id, doc_id, row_no, code, title, status) "
                                       "VALUES (@caseWait, @docId, 1, 'CIS 210', 'Data Structures', 'WITH_EVALUATOR') RETURNING course_id", {"caseWait": case_wait, "docId": doc_id}))
        packet_id = int(factory.scalar(
            "INSERT INTO evaluator_packets (case_id, department, evaluator_email, evaluator_name, version, message_id) "
            "VALUES (@caseWait, 'Computer Science', @evaluator, 'Dr. Test Evaluator', 1, @mid) RETURNING packet_id", {"caseWait": case_wait, "evaluator": evaluator, "mid": f"packet-{tag}@test.invalid"}))
        factory.execute("INSERT INTO packet_items (packet_id, item_no, course_id) VALUES (@packetId, 1, @courseId)", {"packetId": packet_id, "courseId": course_id})

        # ---- T13: human review, quarantine
        review = alert_repo.get_new_human_review()
        check(any(r.case_id == case_review for r in review) and not any(r.case_id == case_wait for r in review),
              "T13. a case in human review that staff were not told about is found; a case with an evaluator is not")
        raised = alerts.raise_(f"human_review:{case_review}", case_review, "A case was sent to human review", "test reason", "test action", "Alert Tester")
        mail = gateway.sent[-1] if gateway.sent else None
        check(raised and mail is not None and mail.to == staff and mail.subject == f"[{case_review}] Needs a person: A case was sent to human review"
              and "test reason" in mail.text_body and "test action" in mail.text_body and "Alert Tester" in mail.text_body and "test reason" in mail.html_body,
              "T13. the alert is emailed to the staff address with the case, the reason and what to do", mail.subject if mail else None)
        again = alerts.raise_(f"human_review:{case_review}", case_review, "A case was sent to human review", "test reason", "test action", "Alert Tester")
        check(not again and len(gateway.sent) == 1, "T13. the same issue never alerts twice")
        check(not any(r.case_id == case_review for r in alert_repo.get_new_human_review())
              and factory.scalar("SELECT COUNT(*) FROM staff_alerts WHERE case_id = @caseReview AND emailed_at IS NOT NULL", {"caseReview": case_review}) == 1,
              "T13. once told, the case is no longer listed, and the alert is marked as emailed")
        check(len(alert_repo.get_new_quarantined()) >= 0, "T13. the quarantine query runs (what was quarantined before alerts existed is not re-alerted)")

        factory.execute("UPDATE rule_settings SET value = @v WHERE setting_key = 'staff.alert_email'", {"v": f"{tag}-alerts@test.invalid"})
        before = len(gateway.sent)
        alerts.raise_(f"human_review:{case_review}-2", case_review, "Another issue", "r", "a", None)
        check(len(gateway.sent) == before + 1 and gateway.sent[-1].to == f"{tag}-alerts@test.invalid", "T13. staff.alert_email, when set, is used instead of staff.posting_email")
        factory.execute("UPDATE rule_settings SET value = '' WHERE setting_key = 'staff.alert_email'")

        # ---- T14: evaluator reminders (days: 3 and 7, escalation 10)
        only = [case_wait]
        sent_before = len(gateway.sent)
        d0 = reminders(0.5).run(only)
        check(d0.reminded == 0 and d0.escalated == 0 and len(gateway.sent) == sent_before, "T14. a packet inside its waiting time is not chased", d0.summary)

        d4 = reminders(4).run(only)
        rem = gateway.sent[sent_before] if len(gateway.sent) > sent_before else None
        token = decision_token.create(hmac_key_bytes(decision), case_wait, packet_id, 1, evaluator)
        check(d4.reminded == 1 and rem is not None and rem.to == evaluator
              and rem.subject.startswith(f"Reminder: [{case_wait}][{token}] Decision still needed: Alert Tester, Computer Science (1 course)")
              and "C1: CIS 210 Data Structures" in rem.text_body and "waiting 4 days" in rem.text_body and "last reminder" not in rem.text_body
              and rem.in_reply_to == f"packet-{tag}@test.invalid",
              "T14. after 3 days the evaluator gets a reminder with the signed tag, the waiting course and a reply to the packet", rem.subject if rem else None)
        check(subject_tags.find_decision_token(rem.subject if rem else "") == token, "T14. the reminder's subject still carries the decision tag the reply check looks for")

        d4b = reminders(4.5).run(only)
        check(d4b.reminded == 0 and len(gateway.sent) == sent_before + 1, "T14. the same reminder is not sent twice", d4b.summary)

        d8 = reminders(8).run(only)
        rem2 = gateway.sent[-1]
        check(d8.reminded == 1 and rem2.to == evaluator and "last reminder" in rem2.text_body, "T14. after 7 days a second, final reminder says it is the last one", d8.summary)

        d11 = reminders(11).run(only)
        esc = gateway.sent[-1]
        check(d11.escalated == 1 and esc.to == staff and esc.subject == f"[{case_wait}] Needs a person: An evaluator has not answered"
              and "Dr. Test Evaluator" in esc.text_body and "05-With-Evaluator" in esc.text_body,
              "T14. after 10 days staff are told (and not the evaluator again)", f"{d11.summary} | {esc.subject}")
        sent_now = len(gateway.sent)
        d12 = reminders(12).run(only)
        check(d12.reminded + d12.escalated == 0 and len(gateway.sent) == sent_now, "T14. after the escalation nothing more is sent", d12.summary)

        # an answered course takes the packet out of the reminders
        factory.execute("UPDATE courses SET status = 'ELECTIVE' WHERE course_id = @courseId; DELETE FROM packet_reminders WHERE packet_id = @packetId",
                        {"courseId": course_id, "packetId": packet_id})
        d20 = reminders(20).run(only)
        check(d20.reminded + d20.escalated + d20.waiting == 0, "T14. a packet whose courses are all decided is never chased", d20.summary)
    finally:
        factory.execute("UPDATE rule_settings SET value = @staffBefore WHERE setting_key = 'staff.posting_email'; "
                        "UPDATE rule_settings SET value = @alertBefore WHERE setting_key = 'staff.alert_email'", {"staffBefore": staff_before, "alertBefore": alert_before})
        factory.execute("""DELETE FROM packet_reminders WHERE packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id IN (@caseWait, @caseReview));
            DELETE FROM packet_items WHERE packet_id IN (SELECT packet_id FROM evaluator_packets WHERE case_id IN (@caseWait, @caseReview));
            DELETE FROM evaluator_packets WHERE case_id IN (@caseWait, @caseReview);
            DELETE FROM courses WHERE case_id IN (@caseWait, @caseReview);
            DELETE FROM documents WHERE case_id IN (@caseWait, @caseReview);
            DELETE FROM staff_alerts WHERE case_id IN (@caseWait, @caseReview);
            DELETE FROM outbound_log WHERE case_id IN (@caseWait, @caseReview);
            DELETE FROM cases WHERE case_id IN (@caseWait, @caseReview);
            DELETE FROM students WHERE bu_id = @studentId""", {"caseWait": case_wait, "caseReview": case_review, "studentId": student_id})

    print("ALL PASSED" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    return exit_code(run_checks(attr(container, "sql_connection_factory"), attr(container, "schema_migrator")))

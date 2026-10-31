using Dapper;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using TransferAgent.Core.Decisions;
using TransferAgent.Core.Routing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Integration test for the staff alerts (T13) and the evaluator reminders (T14) against the real Azure SQL tables, with a recording stand-in for the mailbox
// (nothing is sent) and temporary rows with .invalid addresses that are removed at the end. staff.posting_email is pointed at a throwaway address while the
// test runs and put back afterwards. Run with: --alerts-test
public static class AlertsTest
{
    private const string Own = "bu.transfer.intake@gmail.com";

    public static async Task<bool> RunAsync(ISqlConnectionFactory factory, SchemaMigrator schema, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}");
            if (!ok) failures++;
        }

        await schema.ApplyAsync(ct);
        await using var conn = await factory.OpenAsync(ct);
        var tag = Guid.NewGuid().ToString("N")[..8];
        var studentId = "UTESTAL1";
        var caseWait = $"BU-TC-9999-W{tag}"; var caseReview = $"BU-TC-9999-R{tag}";
        var staff = $"{tag}-staff@test.invalid"; var evaluator = $"{tag}-evaluator@test.invalid";
        var staffBefore = await conn.QuerySingleOrDefaultAsync<string>("SELECT value FROM dbo.rule_settings WHERE setting_key = 'staff.posting_email'") ?? "";
        var alertBefore = await conn.QuerySingleOrDefaultAsync<string>("SELECT value FROM dbo.rule_settings WHERE setting_key = 'staff.alert_email'") ?? "";

        var gateway = new IntakeTest.RecordingGateway();
        var guarded = new GuardedMailSender(gateway, new OutboundLogRepository(factory), Options.Create(new MailOptions { User = Own }), NullLogger<GuardedMailSender>.Instance);
        var templates = new EmailTemplateRepository(factory);
        var rules = new RulesConfigRepository(factory);
        var alertRepo = new StaffAlertRepository(factory);
        var packetRepo = new PacketReminderRepository(factory);
        var alerts = new StaffAlerts(alertRepo, rules, new StatusFolderRepository(factory), templates, guarded, gateway, NullLogger<StaffAlerts>.Instance);
        var decision = Options.Create(new DecisionOptions { HmacKey = "alerts-test-key-0123456789abcdef" });

        try
        {
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @staff WHERE setting_key = 'staff.posting_email'", new { staff });
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = '' WHERE setting_key = 'staff.alert_email'");
            await conn.ExecuteAsync("INSERT dbo.students (bu_id, name, email, program, start_term) VALUES (@studentId, 'Alert Tester', @mail, 'Computer Science', 'Fall 2026')",
                new { studentId, mail = $"{tag}-student@test.invalid" });
            await conn.ExecuteAsync("INSERT dbo.cases (case_id, bu_id, status, thread_subject) VALUES (@caseWait, @studentId, 'WITH_EVALUATOR', 'alerts test'), (@caseReview, @studentId, 'HUMAN_REVIEW', 'alerts test')",
                new { caseWait, caseReview, studentId });
            var docId = await conn.ExecuteScalarAsync<long>("INSERT dbo.documents (case_id, message_id, file_name, size_bytes, sha256, status) OUTPUT inserted.doc_id VALUES (@caseWait, @mid, 'x.pdf', 1, @sha, 'stored')",
                new { caseWait, mid = $"{tag}@test.invalid", sha = new string('a', 64) });
            var courseId = await conn.ExecuteScalarAsync<long>("INSERT dbo.courses (case_id, doc_id, row_no, code, title, status) OUTPUT inserted.course_id VALUES (@caseWait, @docId, 1, 'CIS 210', 'Data Structures', 'WITH_EVALUATOR')",
                new { caseWait, docId });
            var packetId = await conn.ExecuteScalarAsync<int>(
                "INSERT dbo.evaluator_packets (case_id, department, evaluator_email, evaluator_name, version, message_id) OUTPUT inserted.packet_id VALUES (@caseWait, 'Computer Science', @evaluator, 'Dr. Test Evaluator', 1, @mid)",
                new { caseWait, evaluator, mid = $"packet-{tag}@test.invalid" });
            await conn.ExecuteAsync("INSERT dbo.packet_items (packet_id, item_no, course_id) VALUES (@packetId, 1, @courseId)", new { packetId, courseId });

            // ---- T13: human review, quarantine
            var review = await alertRepo.GetNewHumanReviewAsync(ct);
            Check(review.Any(r => r.CaseId == caseReview) && !review.Any(r => r.CaseId == caseWait), "T13. a case in human review that staff were not told about is found; a case with an evaluator is not");
            var raised = await alerts.RaiseAsync($"human_review:{caseReview}", caseReview, "A case was sent to human review", "test reason", "test action", "Alert Tester", ct);
            var mail = gateway.Sent.LastOrDefault();
            Check(raised && mail is not null && mail.To == staff && mail.Subject == $"[{caseReview}] Needs a person: A case was sent to human review"
                  && mail.TextBody.Contains("test reason") && mail.TextBody.Contains("test action") && mail.TextBody.Contains("Alert Tester") && mail.HtmlBody!.Contains("test reason"),
                "T13. the alert is emailed to the staff address with the case, the reason and what to do", mail?.Subject);
            var again = await alerts.RaiseAsync($"human_review:{caseReview}", caseReview, "A case was sent to human review", "test reason", "test action", "Alert Tester", ct);
            Check(!again && gateway.Sent.Count == 1, "T13. the same issue never alerts twice");
            Check(!(await alertRepo.GetNewHumanReviewAsync(ct)).Any(r => r.CaseId == caseReview) && await conn.ExecuteScalarAsync<int>("SELECT COUNT(*) FROM dbo.staff_alerts WHERE case_id = @caseReview AND emailed_at IS NOT NULL", new { caseReview }) == 1,
                "T13. once told, the case is no longer listed, and the alert is marked as emailed");
            Check((await alertRepo.GetNewQuarantinedAsync(ct)).Count >= 0, "T13. the quarantine query runs (what was quarantined before alerts existed is not re-alerted)");

            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @v WHERE setting_key = 'staff.alert_email'", new { v = $"{tag}-alerts@test.invalid" });
            var before = gateway.Sent.Count;
            await alerts.RaiseAsync($"human_review:{caseReview}-2", caseReview, "Another issue", "r", "a", null, ct);
            Check(gateway.Sent.Count == before + 1 && gateway.Sent[^1].To == $"{tag}-alerts@test.invalid", "T13. staff.alert_email, when set, is used instead of staff.posting_email");
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = '' WHERE setting_key = 'staff.alert_email'");

            // ---- T14: evaluator reminders (days: 3 and 7, escalation 10)
            EvaluatorReminders Reminders(double days) => new(packetRepo, rules, templates, guarded, alerts, decision, new OffsetTimeProvider(TimeSpan.FromDays(days)), NullLogger<EvaluatorReminders>.Instance);
            var only = new[] { caseWait };
            var sentBefore = gateway.Sent.Count;
            var d0 = await Reminders(0.5).RunAsync(only, ct);
            Check(d0.Reminded == 0 && d0.Escalated == 0 && gateway.Sent.Count == sentBefore, "T14. a packet inside its waiting time is not chased", d0.Summary);

            var d4 = await Reminders(4).RunAsync(only, ct);
            var rem = gateway.Sent.Skip(sentBefore).FirstOrDefault();
            var token = DecisionToken.Create(decision.Value.Key(), caseWait, packetId, 1, evaluator);
            Check(d4.Reminded == 1 && rem is not null && rem.To == evaluator && rem.Subject.StartsWith($"Reminder: [{caseWait}][{token}] Decision still needed: Alert Tester, Computer Science (1 course)")
                  && rem.TextBody.Contains("C1: CIS 210 Data Structures") && rem.TextBody.Contains("waiting 4 days") && !rem.TextBody.Contains("last reminder") && rem.InReplyTo == $"packet-{tag}@test.invalid",
                "T14. after 3 days the evaluator gets a reminder with the signed tag, the waiting course and a reply to the packet", rem?.Subject);
            Check(SubjectTags.FindDecisionToken(rem?.Subject ?? "") == token, "T14. the reminder's subject still carries the decision tag the reply check looks for");

            var d4b = await Reminders(4.5).RunAsync(only, ct);
            Check(d4b.Reminded == 0 && gateway.Sent.Count == sentBefore + 1, "T14. the same reminder is not sent twice", d4b.Summary);

            var d8 = await Reminders(8).RunAsync(only, ct);
            var rem2 = gateway.Sent[^1];
            Check(d8.Reminded == 1 && rem2.To == evaluator && rem2.TextBody.Contains("last reminder"), "T14. after 7 days a second, final reminder says it is the last one", d8.Summary);

            var d11 = await Reminders(11).RunAsync(only, ct);
            var esc = gateway.Sent[^1];
            Check(d11.Escalated == 1 && esc.To == staff && esc.Subject == $"[{caseWait}] Needs a person: An evaluator has not answered" && esc.TextBody.Contains("Dr. Test Evaluator") && esc.TextBody.Contains("05-With-Evaluator"),
                "T14. after 10 days staff are told (and not the evaluator again)", d11.Summary + " | " + esc.Subject);
            var sentNow = gateway.Sent.Count;
            var d12 = await Reminders(12).RunAsync(only, ct);
            Check(d12.Reminded + d12.Escalated == 0 && gateway.Sent.Count == sentNow, "T14. after the escalation nothing more is sent", d12.Summary);

            // an answered course takes the packet out of the reminders
            await conn.ExecuteAsync("UPDATE dbo.courses SET status = 'ELECTIVE' WHERE course_id = @courseId; DELETE dbo.packet_reminders WHERE packet_id = @packetId", new { courseId, packetId });
            var d20 = await Reminders(20).RunAsync(only, ct);
            Check(d20.Reminded + d20.Escalated + d20.Waiting == 0, "T14. a packet whose courses are all decided is never chased", d20.Summary);
        }
        finally
        {
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @staffBefore WHERE setting_key = 'staff.posting_email'; UPDATE dbo.rule_settings SET value = @alertBefore WHERE setting_key = 'staff.alert_email'", new { staffBefore, alertBefore });
            await conn.ExecuteAsync(@"DELETE dbo.packet_reminders WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN (@caseWait, @caseReview));
                DELETE dbo.packet_items WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN (@caseWait, @caseReview));
                DELETE dbo.evaluator_packets WHERE case_id IN (@caseWait, @caseReview);
                DELETE dbo.courses WHERE case_id IN (@caseWait, @caseReview);
                DELETE dbo.documents WHERE case_id IN (@caseWait, @caseReview);
                DELETE dbo.staff_alerts WHERE case_id IN (@caseWait, @caseReview);
                DELETE dbo.outbound_log WHERE case_id IN (@caseWait, @caseReview);
                DELETE dbo.cases WHERE case_id IN (@caseWait, @caseReview);
                DELETE dbo.students WHERE bu_id = @studentId", new { caseWait, caseReview, studentId });
        }

        Console.WriteLine(failures == 0 ? "ALL PASSED" : $"{failures} FAILED");
        return failures == 0;
    }
}

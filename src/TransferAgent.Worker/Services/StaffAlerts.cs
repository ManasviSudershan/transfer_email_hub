using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Email T13: Credit Evaluation staff are told, once per issue, when something needs a person: a case sent to human review, mail that was quarantined,
// an evaluator who has not answered (EvaluatorReminders). The alert goes to staff.alert_email (or, if that is empty, staff.posting_email), and a copy is
// filed in 97-Escalations. Before this existed, these events were only a line in the worker's log.
public sealed class StaffAlerts(
    StaffAlertRepository repo,
    RulesConfigRepository rules,
    StatusFolderRepository folders,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    IMailGateway mail,
    ILogger<StaffAlerts> log)
{
    // Looks for new issues and alerts staff about each; returns how many alerts were raised.
    public async Task<int> SweepAsync(CancellationToken ct = default)
    {
        var raised = 0;
        foreach (var c in await repo.GetNewHumanReviewAsync(ct))
        {
            var reason = c.WaitingSyllabi > 0
                ? $"{c.WaitingSyllabi} requested syllabus(es) never arrived, even after the reminders, so the case was sent to a person."
                : "The agents could not finish this case on their own (for example a document that could not be read, a doubtful match, or a reply that was not clear).";
            const string action = "Read the case's emails (label BU-Transfer/Cases/<case id>, folder 98-Human-Review) and decide. After the cause is fixed the case can be run again with --review-case <case id>.";
            if (await RaiseAsync($"human_review:{c.CaseId}", c.CaseId, "A case was sent to human review", reason, action.Replace("<case id>", c.CaseId), c.StudentName, ct)) raised++;
        }
        // Courses held for a person while the rest of the case goes on: without this, such a row would wait forever and nobody would know.
        foreach (var group in (await repo.GetNewRowsInReviewAsync(ct)).GroupBy(r => r.CaseId))
        {
            var rows = group.ToList();
            var lines = rows.Select(r => $"{r.Code} {r.Title}{(string.IsNullOrWhiteSpace(r.Term) ? "" : $" ({r.Term})")}: {Why(r.ReasonsJson)}");
            var reason = $"{rows.Count} course(s) could not be decided by the rules and are held for a person; the student's other courses are going on. " + string.Join(" | ", lines);
            var calendarUnknown = rows.FirstOrDefault(r => r.Calendar == "unknown" && r.FormatId is not null);
            var action = calendarUnknown is not null
                ? $"The transcript does not say whether its credits are semester or quarter. Confirm the school's credit system once with --format-verify {calendarUnknown.FormatId} <semester|quarter|trimester>, then run --review-case {group.Key}."
                : $"Check each course against the transcript (label BU-Transfer/Cases/{group.Key}) and decide it with the evaluator, or correct the cause and run --review-case {group.Key}.";
            if (await RaiseAsync($"rows_review:{group.Key}", group.Key, "Courses need a person's decision", reason, action, rows[0].StudentName, ct)) raised++;
        }
        foreach (var q in await repo.GetNewQuarantinedAsync(ct))
        {
            var reason = $"An email was quarantined and not processed: {q.Outcome ?? "failed a safety check"}. Sender: {Clip(q.Sender, 120)}. Subject: \"{Clip(q.Subject, 160)}\".";
            const string action = "Look in folder 99-Quarantine. If the sender is genuine, ask them to send the email again from their registered address. Nothing from the email was processed.";
            if (await RaiseAsync(q.Kind, null, "An email was quarantined", reason, action, null, ct)) raised++;
        }
        return raised;
    }

    // True if this issue was new. The issue is recorded first, so a failed send is not retried every cycle (the row shows emailed_at empty).
    public async Task<bool> RaiseAsync(string kind, string? caseId, string headline, string reason, string action, string? student, CancellationToken ct = default)
    {
        if (!await repo.TryRecordAsync(kind, caseId, reason, ct)) return false;

        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
        var list = settings.GetValueOrDefault("staff.alert_email");
        if (string.IsNullOrWhiteSpace(list)) list = settings.GetValueOrDefault("staff.posting_email") ?? "";
        var to = list.Split([',', ';'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (to.Length == 0)
        {
            log.LogWarning("Staff alert not emailed (no staff.alert_email or staff.posting_email set): {Headline} {Case}: {Reason}", headline, caseId, reason);
            return true;
        }

        var template = await templates.GetAsync("staff_alert", ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["case_id"] = caseId ?? "BU Transfer", ["headline"] = headline, ["student"] = student ?? "", ["reason"] = reason, ["action"] = action,
        });
        var anySent = false;
        foreach (var address in to)
        {
            var message = new OutboundMessage(address, rendered.Subject, rendered.Text, rendered.Html);
            var result = await sender.SendAsync(message, "staff_alert", caseId, ct);
            if (result.Sent) anySent = true;
            else log.LogWarning("Staff alert to {To} not sent: {Reason}", address, result.BlockedReason);
        }
        if (anySent)
        {
            await repo.MarkEmailedAsync(kind, ct);
            try
            {
                var escalations = (await folders.GetAllAsync(ct)).FirstOrDefault(f => f.StatusKey == "escalations")?.FolderPath;
                if (escalations is not null) await mail.AppendAsync(escalations, new OutboundMessage(to[0], rendered.Subject, rendered.Text, rendered.Html), ct);
            }
            catch (Exception ex) when (ex is not OperationCanceledException) { log.LogWarning(ex, "Staff alert sent, but the copy in 97-Escalations could not be filed."); }
        }
        log.LogWarning("Staff alert ({Kind}): {Headline} {Case}. Emailed: {Sent}", kind, headline, caseId, anySent);
        return true;
    }

    // The reasons that explain the hold (not the routine "grade is C or higher" and deadline lines).
    private static string Why(string? reasonsJson)
    {
        try
        {
            var all = System.Text.Json.JsonSerializer.Deserialize<List<string>>(reasonsJson ?? "[]") ?? [];
            var why = all.Where(r => !r.StartsWith("The grade ", StringComparison.Ordinal) && !r.Contains("one-year deadline", StringComparison.Ordinal)).ToList();
            return Clip(string.Join(" ", why.Count > 0 ? why : all), 300);
        }
        catch (System.Text.Json.JsonException) { return "(reasons could not be read)"; }
    }

    private static string Clip(string? s, int max) => string.IsNullOrEmpty(s) ? "(none)" : s.Length <= max ? s : s[..max] + "...";
}

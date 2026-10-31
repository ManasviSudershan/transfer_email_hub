using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record ReminderRun(int Reminded, int Escalated, int Waiting, string Summary);

// Task 4.4: syllabi that have not arrived. After each reminder day (default 5 and 10) one email lists what is still missing; after the
// escalation day (default 14) the case goes to a person. One step per run, so a worker that was off for a week sends one reminder, not two.
// The days are calendar days counted from the oldest open request of the case, and live in rule_settings.
// A reminder that could not be sent (rate limit) is not counted as sent, so the next run tries again.
public sealed class SyllabusReminders(
    SyllabusRequestRepository requests,
    CaseRepository cases,
    IdentityRepository identities,
    RulesConfigRepository rules,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    TimeProvider clock,
    ILogger<SyllabusReminders> log)
{
    public async Task<ReminderRun> RunAsync(CancellationToken ct = default) => await RunAsync(null, ct);

    // onlyCases limits the run to those cases (used by tests, which must never remind a real student).
    public async Task<ReminderRun> RunAsync(IReadOnlyCollection<string>? onlyCases, CancellationToken ct = default)
    {
        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
        var reminderDays = ParseDays(settings.GetValueOrDefault("syllabus.reminder_days"), [5, 10]);
        var escalateDay = ParseDays(settings.GetValueOrDefault("syllabus.escalate_days"), [14]).Last();
        var now = clock.GetUtcNow().UtcDateTime;

        int reminded = 0, escalated = 0, waiting = 0;
        foreach (var group in (await requests.GetAllOpenAsync(ct)).Where(r => onlyCases is null || onlyCases.Contains(r.CaseId)).GroupBy(r => r.CaseId))
        {
            var open = group.ToList();
            var ageDays = (now - open.Min(r => r.RequestedAt)).TotalDays;
            var done = open.Max(r => r.RemindersSent);                    // 0, 1, 2 reminders sent; 3 = escalated
            var due = reminderDays.Count(d => ageDays >= d) + (ageDays >= escalateDay ? 1 : 0);
            if (due <= done) { waiting++; continue; }

            var theCase = await cases.FindAsync(group.Key, ct);
            if (theCase is null || theCase.Status != "AWAITING_SYLLABUS") { waiting++; continue; }   // a person already has it, or it moved on

            var next = done + 1;
            if (next > reminderDays.Count)
            {
                await cases.SetStatusAsync(theCase.CaseId, "HUMAN_REVIEW", ct);
                await requests.MarkRemindedAsync(theCase.CaseId, next, now, ct);
                log.LogWarning("Case {Case} has waited {Days:0} days for {Count} syllabus(es); moved to human review.", theCase.CaseId, ageDays, open.Count);
                escalated++;
                continue;
            }

            var student = theCase.BuId is null ? null : await identities.FindByBuIdAsync(theCase.BuId, ct);
            if (student?.Email is null) { log.LogWarning("Case {Case} has no student email; no reminder sent.", theCase.CaseId); waiting++; continue; }

            string School(string? s) => System.Globalization.CultureInfo.InvariantCulture.TextInfo.ToTitleCase((s ?? "your school").ToLowerInvariant());
            var template = await templates.GetAsync("syllabus_reminder", ct);
            var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
            {
                ["subject"] = theCase.ThreadSubject,
                ["first_name"] = student.Name?.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "",
                ["case_id"] = theCase.CaseId,
                ["days"] = (int)Math.Floor(ageDays),
                ["final"] = next == reminderDays.Count,
                ["example"] = open[0].Code?.Trim() ?? "CS 101",
                ["missing"] = open.Select(r => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                    { ["code"] = r.Code, ["title"] = r.Title, ["school"] = School(r.School) }).ToList(),
            });
            var references = new List<string>();
            if (!string.IsNullOrWhiteSpace(theCase.StudentMessageId)) references.Add(theCase.StudentMessageId);
            if (!string.IsNullOrWhiteSpace(theCase.ReceiptMessageId)) references.Add(theCase.ReceiptMessageId);
            var sent = await sender.SendAsync(
                new OutboundMessage(student.Email, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: theCase.ReceiptMessageId ?? theCase.StudentMessageId, References: references),
                "syllabus_reminder", theCase.CaseId, ct);
            if (sent.Sent) { await requests.MarkRemindedAsync(theCase.CaseId, next, now, ct); reminded++; }
            else log.LogWarning("Reminder {N} for {Case} was not sent: {Reason}", next, theCase.CaseId, sent.BlockedReason);
        }
        return new(reminded, escalated, waiting, $"{reminded} reminder(s) sent, {escalated} case(s) sent to a person, {waiting} case(s) still inside their waiting time");
    }

    private static List<int> ParseDays(string? text, List<int> fallback)
    {
        var days = (text ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Select(s => int.TryParse(s, out var d) && d > 0 ? d : -1).ToList();
        return days.Count == 0 || days.Contains(-1) ? fallback : [.. days.OrderBy(d => d)];
    }
}

// The same clock, moved forward: lets a person (or a test) see what the reminders do after N days without waiting.
public sealed class OffsetTimeProvider(TimeSpan offset) : TimeProvider
{
    public override DateTimeOffset GetUtcNow() => base.GetUtcNow() + offset;
}

// Runs the reminder check and the matching sweep every 15 minutes while the worker is up (and once shortly after it starts).
public sealed class ReminderLoop(SyllabusReminders reminders, MatchingStage matching, PacketStage packetStage, PostingStage posting,
    EvaluatorReminders evaluatorReminders, StaffAlerts staffAlerts, ILogger<ReminderLoop> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        try { await Task.Delay(TimeSpan.FromSeconds(45), ct); } catch (OperationCanceledException) { return; }
        using var timer = new PeriodicTimer(TimeSpan.FromMinutes(15));
        do
        {
            try
            {
                var run = await reminders.RunAsync(ct);
                if (run.Reminded + run.Escalated > 0) log.LogInformation("Syllabus reminders: {Summary}", run.Summary);
                // the sweep for syllabi that arrived but got no recommendation (a model failure earlier, a restart)
                var pending = await matching.RunPendingAsync(ct);
                if (!pending.StartsWith("nothing")) log.LogInformation("Matching sweep: {Summary}", pending);
                var toEvaluators = await packetStage.RunPendingAsync(ct);
                if (!toEvaluators.StartsWith("nothing")) log.LogInformation("Evaluator packets: {Summary}", toEvaluators);
                var posted = await posting.RunAsync(false, false, ct);
                if (posted.Cases > 0 || posted.Summary.Contains("closed")) log.LogInformation("Posting list: {Summary}", posted.Summary);
                // evaluators who have not answered, then anything that needs a person (including what the reminders above just escalated)
                var overdue = await evaluatorReminders.RunAsync(ct);
                if (overdue.Reminded + overdue.Escalated > 0) log.LogInformation("Evaluator reminders: {Summary}", overdue.Summary);
                var alertsRaised = await staffAlerts.SweepAsync(ct);
                if (alertsRaised > 0) log.LogInformation("Staff alerts raised: {Count}", alertsRaised);
            }
            catch (Exception ex) when (ex is not OperationCanceledException) { log.LogError(ex, "Syllabus reminder check failed; trying again in 15 minutes."); }
        }
        while (await WaitAsync(timer, ct));
    }

    private static async Task<bool> WaitAsync(PeriodicTimer timer, CancellationToken ct)
    {
        try { return await timer.WaitForNextTickAsync(ct); } catch (OperationCanceledException) { return false; }
    }
}

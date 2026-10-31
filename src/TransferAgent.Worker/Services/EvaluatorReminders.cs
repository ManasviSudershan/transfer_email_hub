using Microsoft.Extensions.Options;
using TransferAgent.Core.Decisions;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record EvaluatorReminderRun(int Reminded, int Escalated, int Waiting, string Summary);

// Email T14: an evaluator who has not answered a packet is reminded (default after 3 and 7 days), and after 10 days Credit Evaluation staff are told (T13).
// The days are calendar days since the packet was sent and live in rule_settings (evaluator.reminder_days, evaluator.escalate_days). One step per run, so a worker
// that was off for a week sends one reminder, not two. The reminder keeps the signed [DEC-...] tag in its subject, so a reply to it is accepted like a reply to the packet.
public sealed class EvaluatorReminders(
    PacketReminderRepository packets,
    RulesConfigRepository rules,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    StaffAlerts alerts,
    IOptions<DecisionOptions> decision,
    TimeProvider clock,
    ILogger<EvaluatorReminders> log)
{
    public async Task<EvaluatorReminderRun> RunAsync(CancellationToken ct = default) => await RunAsync(null, ct);

    // onlyCases limits the run to those cases (used by tests, which must never remind a real evaluator).
    public async Task<EvaluatorReminderRun> RunAsync(IReadOnlyCollection<string>? onlyCases, CancellationToken ct = default)
    {
        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
        var reminderDays = ParseDays(settings.GetValueOrDefault("evaluator.reminder_days"), [3, 7]);
        var escalateDay = ParseDays(settings.GetValueOrDefault("evaluator.escalate_days"), [10]).Last();
        var now = clock.GetUtcNow().UtcDateTime;
        var key = decision.Value.Key();

        int reminded = 0, escalated = 0, waiting = 0;
        foreach (var p in (await packets.GetUnansweredAsync(ct)).Where(p => onlyCases is null || onlyCases.Contains(p.CaseId)))
        {
            var ageDays = (now - p.SentAt).TotalDays;
            var due = reminderDays.Count(d => ageDays >= d) + (ageDays >= escalateDay ? 1 : 0);
            if (due <= p.RemindersDone) { waiting++; continue; }

            var next = p.RemindersDone + 1;
            var student = string.IsNullOrWhiteSpace(p.StudentName) ? "a student" : p.StudentName;
            if (next > reminderDays.Count)
            {
                var who = string.IsNullOrWhiteSpace(p.EvaluatorName) ? p.EvaluatorEmail : $"{p.EvaluatorName} ({p.EvaluatorEmail})";
                await alerts.RaiseAsync($"evaluator_overdue:{p.PacketId}", p.CaseId, "An evaluator has not answered",
                    $"{who}, {p.Department}, has not answered the decision packet sent {(int)Math.Floor(ageDays)} days ago, even after {reminderDays.Count} reminder(s).",
                    "Contact the evaluator, or ask another evaluator of the department. The packet is in folder 05-With-Evaluator; a decision can still be sent by replying to it.",
                    student, ct);
                await packets.RecordAsync(p.PacketId, next, ct);
                escalated++;
                continue;
            }

            var waitingItems = await packets.GetWaitingItemsAsync(p.PacketId, ct);
            var token = DecisionToken.Create(key, p.CaseId, p.PacketId, p.Version, p.EvaluatorEmail);
            var original = TemplateRenderer.Render((await templates.GetAsync("evaluator_packet", ct)).SubjectTemplate, "", null, new Dictionary<string, object?>
            {
                ["case_id"] = p.CaseId, ["token"] = token, ["student_name"] = student, ["department"] = p.Department,
                ["items"] = Enumerable.Repeat<object?>(null, p.TotalItems).ToList(),
            }).Subject;
            var template = await templates.GetAsync("evaluator_reminder", ct);
            var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
            {
                ["case_id"] = p.CaseId, ["token"] = token, ["student_name"] = student, ["department"] = p.Department,
                ["evaluator_name"] = string.IsNullOrWhiteSpace(p.EvaluatorName) ? "colleague" : p.EvaluatorName,
                ["days"] = (int)Math.Floor(ageDays), ["final"] = next == reminderDays.Count, ["original_subject"] = original,
                ["waiting"] = waitingItems.Select(w => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                    { ["label"] = $"C{w.ItemNo}", ["code"] = w.Code ?? "", ["title"] = w.Title ?? "" }).ToList(),
            });
            var sent = await sender.SendAsync(new OutboundMessage(p.EvaluatorEmail, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: p.MessageId, References: [p.MessageId]),
                "evaluator_reminder", p.CaseId, ct);
            if (sent.Sent) { await packets.RecordAsync(p.PacketId, next, ct); reminded++; }
            else log.LogWarning("Evaluator reminder {N} for packet {Packet} ({Case}) was not sent: {Reason}", next, p.PacketId, p.CaseId, sent.BlockedReason);
        }
        return new(reminded, escalated, waiting, $"{reminded} evaluator reminder(s) sent, {escalated} escalated to staff, {waiting} packet(s) still inside their waiting time");
    }

    private static List<int> ParseDays(string? text, List<int> fallback)
    {
        var days = (text ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Select(s => int.TryParse(s, out var d) && d > 0 ? d : -1).ToList();
        return days.Count == 0 || days.Contains(-1) ? fallback : [.. days.OrderBy(d => d)];
    }
}

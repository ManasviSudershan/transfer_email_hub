using System.Security.Cryptography;
using System.Text;
using TransferAgent.Core.Rules;
using TransferAgent.Core.Status;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record StatusSendResult(bool Sent, string Summary, RenderedEmail? Email = null);

public interface IStatusNotifier
{
    // force: send even if the student already has this exact news (when the student asked).
    Task<StatusSendResult> SendAsync(string caseId, string reason, bool force = false, CancellationToken ct = default);
}

// Tasks 7.1 and 7.6: a plain-language update for the student at every change that matters (an evaluator decision, a case settled by earlier BU decisions) and
// whenever they ask. Built entirely by code from the stored states and a template in Azure SQL: no model call, no tokens. The same news is never sent twice.
public sealed class StatusStage(
    CaseSnapshotLoader snapshots,
    StatusRepository status,
    CatalogRepository catalog,
    RulesConfigRepository rules,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    TimeProvider clock,
    ILogger<StatusStage> log) : IStatusNotifier
{
    public async Task<StatusSendResult> SendAsync(string caseId, string reason, bool force = false, CancellationToken ct = default)
    {
        var built = await BuildAsync(caseId, reason, ct);
        if (built is null) return new(false, "no such case or no student email");
        var (snap, rendered, signature) = built.Value;
        if (!force && await status.LastSignatureAsync(caseId, ct) == signature) return new(false, "the student already has this news");

        var theCase = snap.Case;
        var refs = new List<string>();
        if (!string.IsNullOrWhiteSpace(theCase.StudentMessageId)) refs.Add(theCase.StudentMessageId);
        if (!string.IsNullOrWhiteSpace(theCase.ReceiptMessageId)) refs.Add(theCase.ReceiptMessageId);
        var outcome = await sender.SendAsync(new OutboundMessage(snap.Student!.Email!, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: theCase.ReceiptMessageId ?? theCase.StudentMessageId, References: refs),
            "status_update", caseId, ct);
        if (!outcome.Sent) { log.LogWarning("Status update for {Case} was not sent: {Reason}", caseId, outcome.BlockedReason); return new(false, $"status update NOT sent ({outcome.BlockedReason})", rendered); }
        await status.RecordNotificationAsync(caseId, signature, reason, ct);
        return new(true, "status update sent", rendered);
    }

    // The email as it would be sent, for a preview (--status-case without sending).
    public async Task<RenderedEmail?> PreviewAsync(string caseId, CancellationToken ct = default) => (await BuildAsync(caseId, "preview", ct))?.Item2;

    private async Task<(CaseSnapshot, RenderedEmail, string)?> BuildAsync(string caseId, string reason, CancellationToken ct)
    {
        var snap = await snapshots.LoadAsync(caseId, ct);
        if (snap?.Student?.Email is null) return null;
        var today = clock.GetUtcNow().UtcDateTime;
        var titles = await catalog.GetBuTitlesAsync(ct);
        var config = await rules.LoadAsync(ct);
        var marker = (await rules.GetAllAsync(ct)).FirstOrDefault(r => r.Key == "program.group_c.marker")?.Value ?? "";

        var courses = snap.Courses.Select(c => CaseSnapshotLoader.ToStatusCourse(c, titles)).ToList();
        var summary = StatusReport.Build(courses);

        var satisfied = courses.Where(c => c.State == CourseState.Secured && c.BuCourse is not null).Select(c => c.BuCourse!).ToList();
        var pendingBu = snap.Courses.Where(c => CaseSnapshotLoader.StateOf(c) is CourseState.WithEvaluator or CourseState.Reviewing or CourseState.NeedsStudent).Select(c => c.ProposedBuCourse).Where(c => c is not null).Cast<string>().ToList();
        var buCatalog = (await catalog.GetBuCatalogAsync(ct)).Select(c => new BuRequirement(c.Code, titles.GetValueOrDefault(c.Code, ""), c.Program, c.RequirementType)).ToList();
        var progress = DegreeProgress.Build(snap.Student.Program, buCatalog, satisfied, pendingBu, marker);

        string deadlineLine = "";
        if (DeadlinePolicy.Status(snap.Student.StartTerm, DateOnly.FromDateTime(today), config) is { } d)
            deadlineLine = d.Passed ? $"The one-year deadline for transfer credit ({d.Deadline:MMMM d, yyyy}) has passed; please contact Credit Evaluation if you have questions."
                : $"Deadline to finish all transfers: {d.Deadline:MMMM d, yyyy}{(d.Approximate ? " (approximate)" : "")}, {d.DaysRemaining} days from today.";

        var intro = reason switch
        {
            "decision" => "A BU faculty member has made a decision on some of your courses.",
            "official" => "BU has already decided every one of your courses, so nothing more is needed from you.",
            "question" => "Here is where your transfer credit stands.",
            _ => "Here is where your transfer credit stands.",
        };

        var template = await templates.GetAsync("status_update", ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = snap.Case.ThreadSubject,
            ["first_name"] = snap.Student.Name?.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "",
            ["case_id"] = snap.Case.CaseId, ["intro"] = intro, ["headline"] = StatusReport.Headline(summary),
            ["secured_credits"] = StatusReport.Credits(summary.SecuredCredits),
            ["secured"] = summary.Secured.Select(StatusReport.SecuredLine).ToList(),
            ["pending"] = summary.Pending.Select(c => StatusReport.PendingLine(c, today)).ToList(),
            ["not_accepted"] = summary.NotAccepted.Select(StatusReport.NotAcceptedLine).ToList(),
            ["progress"] = progress, ["program"] = snap.Student.Program ?? "", ["deadline_line"] = deadlineLine,
        });

        // what the student can see: the state of every course and the decided details (a change in any of them is news)
        var sig = string.Join('|', snap.Courses.OrderBy(c => c.CourseId).Select(c => $"{c.CourseId}:{c.Status}:{c.BuCourse}:{c.Decision?.Action}:{c.Decision?.Credits}"));
        var signature = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(sig))).ToLowerInvariant();
        return (snap, rendered, signature);
    }
}

using System.Globalization;
using System.Text;
using TransferAgent.Core.Decisions;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Status;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record PostingRunResult(int Cases, int Rows, string Summary, string? Csv = null);
public sealed record CloseResult(string Summary, string FolderKey, IReadOnlyList<string> Closed);

public interface IStaffDirectory
{
    Task<IReadOnlyList<string>> PostingAddressesAsync(CancellationToken ct = default);
    Task<bool> IsStaffAsync(string email, CancellationToken ct = default);
}

// Staff are the addresses in rule_settings 'staff.posting_email' (managed in Azure SQL, comma separated).
public sealed class StaffDirectory(RulesConfigRepository rules) : IStaffDirectory
{
    public async Task<IReadOnlyList<string>> PostingAddressesAsync(CancellationToken ct = default) =>
        ((await rules.GetAllAsync(ct)).FirstOrDefault(r => r.Key == "staff.posting_email")?.Value ?? "")
        .Split([',', ';'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(a => a.ToLowerInvariant()).Distinct().ToList();

    public async Task<bool> IsStaffAsync(string email, CancellationToken ct = default) => (await PostingAddressesAsync(ct)).Contains(email.Trim().ToLowerInvariant());
}

// Tasks 7.2 and 7.3. Email cannot write to the student system, so the last step is a person's: a posting-ready CSV goes to Credit Evaluation staff, who post
// it by hand and answer POSTED <case id>. That closes the case and tells the student. A case with nothing to post (every course denied) closes at once.
public sealed class PostingStage(
    CaseSnapshotLoader snapshots,
    StatusRepository status,
    CaseRepository cases,
    CatalogRepository catalog,
    EquivalencyRepository equivalencies,
    RulesConfigRepository rules,
    IStaffDirectory staff,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    TimeProvider clock,
    ILogger<PostingStage> log)
{
    private sealed record Gathered(string CaseId, string BuId, string StudentName, List<(PostingRow Row, long CourseId)> Rows, CaseSnapshot Snap);

    // force: send now even if a list went out recently (a person asked for it).
    public async Task<PostingRunResult> RunAsync(bool force = false, bool preview = false, CancellationToken ct = default, IReadOnlyCollection<string>? onlyCases = null)
    {
        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
        var every = double.TryParse(settings.GetValueOrDefault("staff.posting_every_hours"), NumberStyles.Number, CultureInfo.InvariantCulture, out var h) ? h : 24;
        if (!force && !preview && await status.LastBatchAtAsync(ct) is { } last && (clock.GetUtcNow().UtcDateTime - last).TotalHours < every) return new(0, 0, "the next posting list is not due yet");

        var gathered = new List<Gathered>();
        var closedNow = new List<string>();
        foreach (var caseId in (await status.GetCasesReadyToPostAsync(ct)).Where(c => onlyCases is null || onlyCases.Contains(c)))
        {
            var g = await GatherAsync(caseId, ct);
            if (g is null) continue;
            if (g.Rows.Count == 0)
            {
                // everything was denied or not eligible: nothing to post, so the case is complete
                if (!preview) { await CloseCaseAsync(g.Snap, "nothing to post", ct); closedNow.Add(caseId); }
                continue;
            }
            gathered.Add(g);
        }
        var rows = gathered.SelectMany(g => g.Rows).ToList();
        if (rows.Count == 0) return new(0, 0, "nothing is waiting to be posted" + (closedNow.Count > 0 ? $"; {closedNow.Count} case(s) with nothing to post were closed" : ""));

        var csv = PostingCsv.Build(rows.Select(r => r.Row));
        if (preview) return new(gathered.Count, rows.Count, "preview", csv);

        var addresses = await staff.PostingAddressesAsync(ct);
        if (addresses.Count == 0) return new(gathered.Count, rows.Count, "no staff address is set (rule_settings staff.posting_email)", csv);

        var t = await templates.GetAsync("posting_list", ct);
        var rendered = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, new Dictionary<string, object?>
        {
            ["rows"] = rows.Count, ["example"] = gathered[0].CaseId,
            ["cases"] = gathered.Select(g => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
            {
                ["case_id"] = g.CaseId, ["student"] = g.StudentName, ["bu_id"] = g.BuId, ["courses"] = g.Rows.Count,
                ["credits"] = StatusReport.Credits(g.Rows.Sum(r => r.Row.BuCreditsAwarded)),
            }).ToList(),
        });
        var attachment = new MailAttachment($"posting-ready-{clock.GetUtcNow():yyyy-MM-dd-HHmm}.csv", "text/csv", new UTF8Encoding(true).GetPreamble().Concat(Encoding.UTF8.GetBytes(csv)).ToArray());
        string? messageId = null;
        var sentTo = new List<string>();
        foreach (var a in addresses)
        {
            var outcome = await sender.SendAsync(new OutboundMessage(a, rendered.Subject, rendered.Text, rendered.Html, Attachments: [attachment]), "posting_list", null, ct);
            if (outcome.Sent) { messageId ??= outcome.MessageId; sentTo.Add(a); } else log.LogWarning("Posting list to {To} was not sent: {Reason}", a, outcome.BlockedReason);
        }
        if (sentTo.Count == 0) return new(gathered.Count, rows.Count, "the posting list could not be sent", csv);

        await status.AddBatchAsync(string.Join(",", sentTo), messageId ?? "", rows.Select(r => (r.Row.CaseId, r.CourseId)).ToList(), ct);
        foreach (var g in gathered) await cases.SetStatusAsync(g.CaseId, "POSTING_SENT", ct);
        return new(gathered.Count, rows.Count, $"posting list with {rows.Count} course(s) of {gathered.Count} case(s) sent to {string.Join(", ", sentTo)}" + (closedNow.Count > 0 ? $"; {closedNow.Count} case(s) with nothing to post were closed" : ""), csv);
    }

    // POSTED <case id> from staff: the case is closed and the student told.
    public async Task<CloseResult> ClosePostedAsync(string? body, string? subject, CancellationToken ct = default)
    {
        var ids = PostedCommand.Parse(body, subject);
        var closed = new List<string>();
        var notes = new List<string>();
        foreach (var id in ids)
        {
            var snap = await snapshots.LoadAsync(id, ct);
            if (snap is null) { notes.Add($"{id}: no such case"); continue; }
            if (snap.Case.Status is not ("READY_TO_POST" or "POSTING_SENT")) { notes.Add($"{id}: not waiting to be posted (status {snap.Case.Status})"); continue; }
            await CloseCaseAsync(snap, "posted by staff", ct);
            closed.Add(id);
        }
        var summary = $"{closed.Count} case(s) closed ({string.Join(", ", closed)})" + (notes.Count > 0 ? "; " + string.Join("; ", notes) : "");
        return new(summary, "closed", closed);
    }

    private async Task CloseCaseAsync(CaseSnapshot snap, string why, CancellationToken ct)
    {
        await cases.SetStatusAsync(snap.Case.CaseId, "CLOSED", ct);
        if (snap.Student?.Email is null) return;
        var titles = await catalog.GetBuTitlesAsync(ct);
        var courses = snap.Courses.Select(c => CaseSnapshotLoader.ToStatusCourse(c, titles)).ToList();
        var summary = StatusReport.Build(courses);
        var t = await templates.GetAsync("case_closed", ct);
        var rendered = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = snap.Case.ThreadSubject, ["first_name"] = snap.Student.Name?.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "", ["case_id"] = snap.Case.CaseId,
            ["posted"] = summary.Secured.Select(StatusReport.SecuredLine).ToList(), ["posted_credits"] = StatusReport.Credits(summary.SecuredCredits),
            ["not_accepted"] = summary.NotAccepted.Select(StatusReport.NotAcceptedLine).ToList(),
        });
        var refs = new List<string>();
        if (!string.IsNullOrWhiteSpace(snap.Case.StudentMessageId)) refs.Add(snap.Case.StudentMessageId);
        if (!string.IsNullOrWhiteSpace(snap.Case.ReceiptMessageId)) refs.Add(snap.Case.ReceiptMessageId);
        var outcome = await sender.SendAsync(new OutboundMessage(snap.Student.Email, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: snap.Case.ReceiptMessageId ?? snap.Case.StudentMessageId, References: refs),
            "case_closed", snap.Case.CaseId, ct);
        if (!outcome.Sent) log.LogWarning("Closing email for {Case} was not sent: {Reason} ({Why})", snap.Case.CaseId, outcome.BlockedReason, why);
    }

    private async Task<Gathered?> GatherAsync(string caseId, CancellationToken ct)
    {
        var snap = await snapshots.LoadAsync(caseId, ct);
        if (snap is null) return null;
        var titles = await catalog.GetBuTitlesAsync(ct);
        var already = (await status.GetPostedCourseIdsAsync(caseId, ct)).ToHashSet();
        var rows = new List<(PostingRow, long)>();
        foreach (var c in snap.Courses.Where(c => c.Status is "MATCHED" or "APPROVED" or "ELECTIVE" && !already.Contains(c.CourseId)))
        {
            var d = c.Decision;
            string approver; DateTime? when; string source; string buCourse; decimal credits;
            if (c.Status == "ELECTIVE") { buCourse = "ELECTIVE"; credits = d?.Credits ?? c.CreditsBu ?? 0; approver = d?.ApprovedBy ?? "?"; when = d?.ConfirmedAt; source = "evaluator decision"; }
            else if (c.Status == "APPROVED") { buCourse = c.BuCourse ?? "?"; credits = d?.Credits ?? c.CreditsBu ?? 0; approver = d?.ApprovedBy ?? "?"; when = d?.ConfirmedAt; source = "evaluator decision"; }
            else
            {
                // matched by an earlier standing BU decision: name who approved that one
                buCourse = c.BuCourse ?? "?"; credits = c.CreditsBu ?? 0;
                var approval = c.InstitutionId is null || c.Code is null ? null : await equivalencies.FindApprovalAsync(c.InstitutionId, CourseCode.Normalise(c.Code), c.CreditsRaw, buCourse, ct);
                approver = approval?.ApprovedBy ?? "standing BU decision"; when = approval?.ApprovedAt; source = approval is null ? "standing BU decision" : $"standing BU decision #{approval.EquivalencyId}";
            }
            rows.Add((new PostingRow(snap.Case.BuId ?? "", snap.Student?.Name ?? "", caseId, c.School, c.Code, c.Title, c.Term, c.CreditsRaw, buCourse, titles.GetValueOrDefault(buCourse), credits, "T", approver, when, source), c.CourseId));
        }
        return new(caseId, snap.Case.BuId ?? "", snap.Student?.Name ?? "", rows, snap);
    }
}

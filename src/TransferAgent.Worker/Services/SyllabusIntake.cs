using TransferAgent.Agents.Documents;
using TransferAgent.Core.Equivalency;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record SyllabusReply(string MessageId, IReadOnlyList<string> References, string FromAddress, string Body);

// FolderKey: where the student's reply is filed (matching when every syllabus is in, awaiting_syllabus while some are missing,
// human_review when nothing was waiting).
// NothingWaiting: the case asked for no syllabus, so the files are not syllabus replies (the caller reviews them as documents).
public sealed record SyllabusIntakeResult(string Summary, string FolderKey, bool NothingWaiting = false);

// Task 4.3: a reply on a case that is waiting for syllabi. Each file (or link) is attached to the one course it belongs to, the request
// is marked received, the course moves to SYLLABUS_RECEIVED, and the student gets one acknowledgement that says what was attached and
// what is still missing. Nothing is guessed: a file that fits no course, or two, is stored and reported back. Whether the document
// really is the syllabus of that course is judged later, by the matcher that reads it (phase 5).
public sealed class SyllabusIntake(
    SyllabusRequestRepository requests,
    CourseRepository courses,
    DocumentRepository documents,
    CaseRepository cases,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    ILogger<SyllabusIntake> log)
{
    public async Task<SyllabusIntakeResult> ReceiveAsync(CaseRecord theCase, string? firstName, SyllabusReply reply, IReadOnlyList<ReviewDocument> docs,
        IReadOnlyList<IReadOnlyDictionary<string, object?>> skipped, CancellationToken ct = default)
    {
        var all = await requests.GetOpenAsync(theCase.CaseId, ct);
        if (all.Count == 0)
        {
            // Nothing was asked for: a corrected or extra transcript, a late file. The caller reviews the files like any submitted document.
            return new($"no syllabus is outstanding on this case", "human_review", NothingWaiting: true);
        }

        var open = all.ToDictionary(r => r.RequestId);
        var candidates = all.Select(r => new SyllabusCandidate(r.RequestId, r.CourseId, r.Code)).ToList();
        var attached = new List<(SyllabusRequestRepository.OpenRequest R, string What)>();
        var unmatched = new List<ReviewDocument>();
        var done = new HashSet<long>();   // requests completed in this reply

        // 1. files: by name, then by the top of the document (PDF), then by elimination
        var pending = new List<ReviewDocument>();
        foreach (var d in docs)
        {
            var remaining = candidates.Where(c => !done.Contains(c.RequestId)).ToList();
            var decision = SyllabusMatcher.Match(d.FileName, null, remaining);
            if (decision.Kind == AttachKind.None && IsPdf(d.FileName))
            {
                var text = await PdfTextExtractor.ExtractAsync(d.Content, ct);
                if (text.Success) decision = SyllabusMatcher.Match(d.FileName, text.Text, remaining);
            }
            if (decision.Candidate is { } c && done.Add(c.RequestId))
            {
                await AttachFileAsync(c, d, decision.Reason, ct);
                attached.Add((open[c.RequestId], "the file " + d.FileName));
            }
            else if (decision.Candidate is not null) await documents.SetKindAsync(d.DocId, "syllabus", ct);   // a second file for a course already covered
            else pending.Add(d);
        }
        var left = candidates.Where(c => !done.Contains(c.RequestId)).ToList();
        if (pending.Count == 1 && left.Count == 1 && docs.Count == 1)
        {
            // one file, one course still open, and the file named no other course: by elimination
            await AttachFileAsync(left[0], pending[0], "the only file, and the only course still waiting", ct);
            done.Add(left[0].RequestId);
            attached.Add((open[left[0].RequestId], "the file " + pending[0].FileName + " (the only one still missing)"));
            pending.Clear();
        }
        foreach (var d in pending) { await documents.SetKindAsync(d.DocId, "unassigned", ct); unmatched.Add(d); }

        // 2. links, only when they stand next to a course code
        var looseLinks = new List<string>();
        foreach (var link in SyllabusMatcher.Links(reply.Body))
        {
            var decision = SyllabusMatcher.MatchLink(link, candidates.Where(c => !done.Contains(c.RequestId)).ToList());
            if (decision.Candidate is { } c && done.Add(c.RequestId))
            {
                await requests.MarkReceivedAsync(c.RequestId, null, link.Url, ct);
                await courses.SetStatusAsync(c.CourseId, "SYLLABUS_RECEIVED", ct);
                attached.Add((open[c.RequestId], "your link"));
            }
            else if (decision.Candidate is null && SyllabusMatcher.HasCourseLink(link.Line)) looseLinks.Add(link.Url);
        }

        // 3. what is still missing decides the case status and the folder
        var missing = all.Where(r => !done.Contains(r.RequestId)).ToList();
        var allIn = missing.Count == 0;
        if (done.Count > 0) await cases.SetStatusAsync(theCase.CaseId, allIn ? "MATCHING" : "AWAITING_SYLLABUS", ct);

        // 4. one acknowledgement
        string School(string? s) => System.Globalization.CultureInfo.InvariantCulture.TextInfo.ToTitleCase((s ?? "your school").ToLowerInvariant());
        var template = await templates.GetAsync("syllabus_received", ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = theCase.ThreadSubject,
            ["first_name"] = firstName ?? "",
            ["case_id"] = theCase.CaseId,
            ["example"] = (missing.Count > 0 ? missing[0].Code : all[0].Code)?.Trim() ?? "CS 101",
            ["received"] = attached.Select(a => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                { ["code"] = a.R.Code, ["title"] = a.R.Title, ["school"] = School(a.R.School), ["what"] = a.What }).ToList(),
            ["unmatched"] = unmatched.Select(u => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?> { ["name"] = u.FileName }).ToList(),
            ["loose_links"] = looseLinks,
            ["skipped"] = skipped,
            ["missing"] = missing.Select(r => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                { ["code"] = r.Code, ["title"] = r.Title, ["school"] = School(r.School) }).ToList(),
        });
        var sent = await sender.SendAsync(
            new OutboundMessage(reply.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: reply.MessageId, References: [.. reply.References, reply.MessageId]),
            "syllabus_received", theCase.CaseId, ct);
        if (!sent.Sent) log.LogWarning("Syllabus acknowledgement for {Case} was not sent: {Reason}", theCase.CaseId, sent.BlockedReason);

        var summary = $"{done.Count} syllabus(es) attached ({string.Join(", ", attached.Select(a => a.R.Code))}); {unmatched.Count} file(s) fit no course; {missing.Count} still missing"
            + (sent.Sent ? "; acknowledgement sent" : $"; acknowledgement NOT sent ({sent.BlockedReason})");
        return new(summary, allIn ? "matching" : "awaiting_syllabus");
    }

    private async Task AttachFileAsync(SyllabusCandidate c, ReviewDocument d, string why, CancellationToken ct)
    {
        await requests.MarkReceivedAsync(c.RequestId, d.DocId, null, ct);
        await courses.SetStatusAsync(c.CourseId, "SYLLABUS_RECEIVED", ct);
        await documents.SetKindAsync(d.DocId, "syllabus", ct);
        await documents.SetContentAsync(d.DocId, "syllabus_attached", why, ct);
    }

    private static bool IsPdf(string fileName) => fileName.TrimEnd('.', ' ').EndsWith(".pdf", StringComparison.OrdinalIgnoreCase);
}

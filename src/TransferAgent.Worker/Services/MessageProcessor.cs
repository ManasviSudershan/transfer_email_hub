using System.Globalization;
using Microsoft.Extensions.Options;
using TransferAgent.Core.Files;
using TransferAgent.Core.Routing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public enum ProcessStatus { Processed, AlreadyProcessed, NotBuiltYet }

public sealed record ProcessResult(ProcessStatus Status, RouteDecision Decision, string? CaseId, string Detail);

// One message, start to finish: route it, claim it, do what the rule says, file it, record it (plan section 6.1).
public sealed class MessageProcessor(
    IMailGateway mail,
    FactsBuilder facts,
    ProcessedMessageRepository processed,
    StatusFolderRepository folders,
    CaseRepository cases,
    IdentityRepository identities,
    EmailTemplateRepository templates,
    DocumentRepository documents,
    IFileStore files,
    GuardedMailSender sender,
    DocumentReviewer reviewer,
    SyllabusIntake syllabusIntake,
    MatchingStage matching,
    IPacketDispatcher evaluatorPackets,
    DecisionCapture decisionCapture,
    InfoAnswerStage infoAnswers,
    IStatusNotifier statusNotifier,
    PostingStage posting,
    TimeProvider clock,
    ILogger<MessageProcessor> log)
{
    private const string CasesRoot = "BU-Transfer/Cases";

    // Actions whose agents do not exist yet. Such messages are left in the INBOX untouched, and not marked processed,
    // so the agent built for them later still finds them.
    private static readonly HashSet<RouteAction> NotBuilt =
        [RouteAction.NewInstitution];

    public async Task<ProcessResult> ProcessAsync(InboundMessage m, CancellationToken ct = default)
    {
        var f = await facts.BuildAsync(m, ct);
        var decision = Router.RouteInbound(f);
        // A question about a case is the status agent's (phase 7), except when an evaluator is waiting for the student's answer: then it IS that answer.
        var answersInfo = decision.Action == RouteAction.AnswerStatus && SubjectTags.FindCaseId(m.Subject) is { } tagged && await infoAnswers.WaitingAsync(tagged, ct);
        if (NotBuilt.Contains(decision.Action) && !answersInfo)
            return new(ProcessStatus.NotBuiltYet, decision, null, $"{decision.Rule} {decision.Action}: agent not built yet");

        if (!await processed.TryClaimAsync(m.MessageId, m.FromAddress, m.Subject, ct))
            return new(ProcessStatus.AlreadyProcessed, decision, null, "already claimed or processed");

        string? caseId = null;
        string? folderKey = null;   // set when the document review decides where the email belongs
        string outcome;
        switch (decision.Action)
        {
            case RouteAction.IntakeAndParse:
                (caseId, outcome, folderKey) = await OpenCaseAsync(m, ct);
                break;
            case RouteAction.AnswerStatus:
                if (answersInfo) (caseId, outcome, folderKey) = await ReceiveInfoAnswerAsync(m, [], ct);
                else
                {
                    // a question about the student's own case (phase 7): the answer is the status update, built from the stored states
                    caseId = SubjectTags.FindCaseId(m.Subject)!;
                    var reply = await statusNotifier.SendAsync(caseId, "question", force: true, ct);
                    outcome = $"question answered with the status update; {reply.Summary}";
                    folderKey = FolderKeyFor((await cases.FindAsync(caseId, ct))?.Status);
                }
                break;
            case RouteAction.ClosePosted:
                try
                {
                    var closed = await posting.ClosePostedAsync(m.TextBody, m.Subject, ct);
                    outcome = closed.Summary;
                    folderKey = closed.FolderKey;
                }
                catch (Exception ex) when (ex is not OperationCanceledException)
                {
                    log.LogWarning(ex, "Closing the posted cases failed.");
                    outcome = $"POSTED reply could not be processed ({ex.GetType().Name}); sent to human review";
                    folderKey = "human_review";
                }
                break;
            case RouteAction.CaptureDecision:
                try { (caseId, outcome, folderKey) = await decisionCapture.HandleAsync(m, ct); }
                catch (Exception ex) when (ex is not OperationCanceledException)
                {
                    // never lose an evaluator's reply: a person looks at it
                    log.LogWarning(ex, "Reading the evaluator reply {Subject} failed.", m.Subject);
                    outcome = $"evaluator reply could not be processed ({ex.GetType().Name}); sent to human review";
                    folderKey = "human_review";
                }
                break;
            case RouteAction.MatchSyllabus:
                (caseId, outcome, folderKey) = await ReceiveSyllabusAsync(m, ct);
                break;
            case RouteAction.ReplyNeedsInfo:
                outcome = await ReplyNeedsInfoAsync(m, ct);
                break;
            case RouteAction.ReplyUnknownSender:
                outcome = await ReplyUnknownSenderAsync(m, ct);
                break;
            case RouteAction.AlertStaff:
                log.LogWarning("Quarantined ({Rule}): {Reason} from {From}; staff are alerted by the alert sweep", decision.Rule, decision.Reason, m.FromAddress);
                await RecordRejectedAsync(m, decision.Reason, ct); // hashes and reasons only: a quarantined file is never written to disk
                outcome = "quarantined; staff alert logged";
                // Only an authenticated, known student gets an explanation; anyone else would be a reply to a possible forger.
                if (decision.Rule == "R2" && f.HasUnsafeAttachment && f.AuthPassed && f.Sender == SenderRole.Student)
                    outcome += "; " + await ReplyUnsafeFileAsync(m, ct);
                break;
            default:
                outcome = decision.Action == RouteAction.HumanReview ? "sent to human review" : "ignored";
                break;
        }

        var folder = await FolderPathAsync(folderKey ?? decision.StatusKey!, ct);
        if (caseId is not null)
        {
            var label = $"{CasesRoot}/{caseId}";
            await mail.EnsureFoldersAsync([label], ct);
            await mail.CopyAsync(m.Folder, m.Uid, label, ct); // the per-case label, so one click shows every email of the case
        }
        await mail.MoveAsync(m.Folder, m.Uid, folder, ct);
        await processed.CompleteAsync(m.MessageId, folder, outcome, caseId, ct);

        log.LogInformation("{Rule} -> {Folder}: {Outcome} (from {From}, \"{Subject}\")", decision.Rule, folder, outcome, m.FromAddress, m.Subject);
        return new(ProcessStatus.Processed, decision, caseId, outcome);
    }

    // R5: create the case, then send the receipt (T1). The case is saved first so a reply that crosses with the
    // receipt already finds it.
    private async Task<(string CaseId, string Outcome, string? FolderKey)> OpenCaseAsync(InboundMessage m, CancellationToken ct)
    {
        var student = await identities.FindAsync(m.FromAddress, ct);
        var caseId = await cases.ReserveCaseIdAsync(clock.GetUtcNow().Year, ct);

        var receipt = await templates.GetAsync("receipt", ct);
        // The case row comes first: the documents rows refer to it, and a reply that crosses with the receipt must find it.
        var thread = TemplateRenderer.Render(receipt.SubjectTemplate, "", null, new Dictionary<string, object?> { ["case_id"] = caseId });
        await cases.InsertAsync(new CaseRecord(caseId, student.BuId!, "INTAKE", thread.Subject, m.MessageId, string.Join(' ', m.References), null), ct);

        var (accepted, skipped, reviewDocs) = await IngestAttachmentsAsync(m, caseId, ct);
        var rendered = TemplateRenderer.Render(receipt.SubjectTemplate, receipt.TextTemplate, receipt.HtmlTemplate, new Dictionary<string, object?>
        {
            ["first_name"] = FirstName(student.Name) ?? "there",
            ["case_id"] = caseId,
            ["received_date"] = m.Date.ToString("MMMM d, yyyy", CultureInfo.InvariantCulture),
            ["files"] = accepted,
            ["skipped_files"] = skipped,
        });

        var sent = await sender.SendAsync(
            new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: ReplyReferences(m)),
            "receipt", caseId, ct);
        if (sent.Sent) await cases.SetReceiptMessageIdAsync(caseId, sent.MessageId!, ct);
        else log.LogWarning("Case {CaseId} opened but the receipt was not sent: {Reason}", caseId, sent.BlockedReason);

        var stored = accepted.Count;
        var summary = sent.Sent
            ? $"case {caseId} opened; {stored} file(s) stored, {skipped.Count} skipped; receipt sent"
            : $"case {caseId} opened; {stored} file(s) stored, {skipped.Count} skipped; receipt NOT sent ({sent.BlockedReason})";

        // Task 3.8: is each document a transcript, and is it this student's? A failure of ours here (model down) defers the check
        // instead of holding the case: the email stays in 01-Intake and the case in INTAKE.
        try
        {
            var record = (await cases.FindAsync(caseId, ct))!;
            var review = await reviewer.ReviewAsync(record, new ReviewStudent(student.Name ?? "", student.Email ?? m.FromAddress, student.StartTerm, student.Program), reviewDocs, ct);
            return (caseId, $"{summary}; review: {review.Summary}", review.FolderKey);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            log.LogWarning(ex, "Document review of {Case} failed; the case stays in intake.", caseId);
            return (caseId, $"{summary}; review deferred ({ex.GetType().Name})", null);
        }
    }

    // where the email of a case belongs on the folder board, from the case status
    private static string FolderKeyFor(string? status) => status switch
    {
        "NEEDS_INFO" => "needs_info",
        "AWAITING_SYLLABUS" or "AWAITING_STUDENT" => "awaiting_syllabus",
        "MATCHING" or "READY_FOR_EVALUATOR" => "matching",
        "WITH_EVALUATOR" => "with_evaluator",
        "DECISION_RECEIVED" => "decision_received",
        "READY_TO_POST" or "POSTING_SENT" => "ready_to_post",
        "CLOSED" => "closed",
        "HUMAN_REVIEW" => "human_review",
        _ => "intake",
    };

    private async Task<(string CaseId, string Outcome, string? FolderKey)> ReceiveInfoAnswerAsync(InboundMessage m, IReadOnlyList<ReviewDocument> docs, CancellationToken ct)
    {
        var caseId = SubjectTags.FindCaseId(m.Subject)!;
        var record = (await cases.FindAsync(caseId, ct))!;
        var student = await identities.FindAsync(m.FromAddress, ct);
        try
        {
            var r = await infoAnswers.ReceiveAsync(record, FirstName(student.Name), m, docs, ct);
            return (caseId, r.Summary, r.FolderKey);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            log.LogWarning(ex, "Passing the student's answer on {Case} to the evaluator failed.", caseId);
            return (caseId, $"answer could not be passed on ({ex.GetType().Name}); sent to human review", "human_review");
        }
    }

    // R4 (task 4.3): the student answered a syllabus request. The router has already checked that the case is theirs.
    private async Task<(string CaseId, string Outcome, string? FolderKey)> ReceiveSyllabusAsync(InboundMessage m, CancellationToken ct)
    {
        var caseId = SubjectTags.FindCaseId(m.Subject)!;
        var record = (await cases.FindAsync(caseId, ct))!;
        var student = await identities.FindAsync(m.FromAddress, ct);
        var (accepted, skipped, docs) = await IngestAttachmentsAsync(m, caseId, ct);
        try
        {
            var result = await syllabusIntake.ReceiveAsync(record, FirstName(student.Name), new SyllabusReply(m.MessageId, m.References, m.FromAddress, m.TextBody), docs, skipped, ct);
            if (result.NothingWaiting && await infoAnswers.WaitingAsync(caseId, ct))
            {
                // an evaluator asked this student a question: the files and text are the answer, not a new transcript
                var answered = await ReceiveInfoAnswerAsync(m, docs, ct);
                return (answered.CaseId, $"{accepted.Count} file(s) stored, {skipped.Count} skipped; {answered.Outcome}", answered.FolderKey);
            }
            if (result.NothingWaiting)
            {
                // No syllabus was asked for: a corrected or extra transcript. Judge it like a first submission; a verified one replaces the problem documents.
                if (docs.Count == 0) return (caseId, $"{accepted.Count} file(s) stored, {skipped.Count} skipped; nothing new to review; " + await TellAboutUnusableFilesAsync(record, student, m, skipped, ct), "human_review");
                var review = await reviewer.ReviewAsync(record, new ReviewStudent(student.Name ?? "", student.Email ?? m.FromAddress, student.StartTerm, student.Program), docs, ct, replacement: true);
                return (caseId, $"{accepted.Count} file(s) stored, {skipped.Count} skipped; reviewed as new documents: {review.Summary}", review.FolderKey);
            }
            // Phase 5: a recommendation for every course whose syllabus has now arrived. A failure here never loses the reply; the sweep retries.
            var matched = "";
            try
            {
                matched = "; matching: " + (await matching.RunForCaseAsync(caseId, ct)).Summary;
                // Phase 6: when every recommendation is ready, the evaluators of the departments concerned receive their packets.
                if ((await cases.FindAsync(caseId, ct))?.Status == "READY_FOR_EVALUATOR") matched += "; evaluators: " + (await evaluatorPackets.RunForCaseAsync(caseId, ct)).Summary;
            }
            catch (Exception ex) when (ex is not OperationCanceledException) { log.LogWarning(ex, "Matching for {Case} failed; it will be retried.", caseId); matched = "; matching deferred"; }
            return (caseId, $"{accepted.Count} file(s) stored, {skipped.Count} skipped; {result.Summary}{matched}", result.FolderKey);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            // Our fault (database or mail): a person looks at it, and the stored files are not lost.
            log.LogWarning(ex, "Syllabus intake for {Case} failed.", caseId);
            return (caseId, $"{accepted.Count} file(s) stored; syllabus intake failed ({ex.GetType().Name})", "human_review");
        }
    }

    // A reply whose files could not be used at all (a copy of a file already received, a type we cannot read): say so, instead of staying silent.
    private async Task<string> TellAboutUnusableFilesAsync(CaseRecord theCase, SenderIdentity student, InboundMessage m,
        IReadOnlyList<IReadOnlyDictionary<string, object?>> skipped, CancellationToken ct)
    {
        if (skipped.Count == 0) return "no email needed";
        var template = await templates.GetAsync("document_issues", ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = theCase.ThreadSubject,
            ["first_name"] = FirstName(student.Name) ?? "",
            ["case_id"] = theCase.CaseId,
            ["items"] = skipped.Select(f => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                { ["message"] = $"We could not use \"{f["name"]}\": {f["reason"]}. If you changed the file, please check that the new version was attached, not the old one." }).ToList(),
            ["ask_student"] = true,
            ["needs_person"] = false,
        });
        var sent = await sender.SendAsync(
            new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: ReplyReferences(m)),
            "document_issues", theCase.CaseId, ct);
        return sent.Sent ? "told the student which files could not be used" : $"notice NOT sent ({sent.BlockedReason})";
    }

    // Hash every attachment, save the usable ones under the case, and record all of them (stored or rejected) in documents.
    private async Task<(List<IReadOnlyDictionary<string, object?>> Accepted, List<IReadOnlyDictionary<string, object?>> Skipped, List<ReviewDocument> ToReview)> IngestAttachmentsAsync(
        InboundMessage m, string caseId, CancellationToken ct)
    {
        var accepted = new List<IReadOnlyDictionary<string, object?>>();
        var skipped = new List<IReadOnlyDictionary<string, object?>>();
        var toReview = new List<ReviewDocument>();
        foreach (var a in m.Attachments)
        {
            var sha = FileHash.Sha256Hex(a.Content);
            var verdict = AttachmentPolicy.Assess(a.FileName, a.ContentType, a.Content.Length);
            string? reason = verdict.Accepted ? null : verdict.Reason;
            if (verdict.Accepted && await documents.HasStoredAsync(caseId, sha, ct)) reason = "a copy of this file was already received";

            if (reason is not null)
            {
                await documents.RecordAsync(new DocumentRecord(caseId, m.MessageId, a.FileName, a.ContentType, a.Content.Length, sha, "rejected", reason, null), ct);
                skipped.Add(new Dictionary<string, object?> { ["name"] = a.FileName, ["reason"] = reason });
                continue;
            }

            var path = await files.SaveAsync(caseId, sha, a.FileName, a.Content, ct);
            var docId = await documents.RecordAsync(new DocumentRecord(caseId, m.MessageId, a.FileName, a.ContentType, a.Content.Length, sha, "stored", null, path), ct);
            toReview.Add(new ReviewDocument(docId, a.FileName, a.Content, sha));
            accepted.Add(new Dictionary<string, object?> { ["name"] = a.FileName, ["size"] = FormatSize(a.Content.Length) });
        }
        return (accepted, skipped, toReview);
    }

    // A quarantined message keeps no files, only evidence: who sent which hash, and why it was refused.
    private async Task RecordRejectedAsync(InboundMessage m, string messageReason, CancellationToken ct)
    {
        foreach (var a in m.Attachments)
        {
            var verdict = AttachmentPolicy.Assess(a.FileName, a.ContentType, a.Content.Length);
            await documents.RecordAsync(new DocumentRecord(null, m.MessageId, a.FileName, a.ContentType, a.Content.Length,
                FileHash.Sha256Hex(a.Content), "rejected", verdict.Status == AttachmentStatus.Unsafe ? verdict.Reason : messageReason, null), ct);
        }
    }

    // T2b: tell a known student why a file was refused.
    private async Task<string> ReplyUnsafeFileAsync(InboundMessage m, CancellationToken ct)
    {
        var template = await templates.GetAsync("unsafe_file", ct);
        var student = await identities.FindAsync(m.FromAddress, ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = ReplySubject(m.Subject),
            ["first_name"] = FirstName(student.Name) ?? "",
            ["files"] = m.Attachments.Where(a => AttachmentPolicy.IsUnsafe(a.FileName, a.ContentType)).Select(a => a.FileName).ToList(),
        });
        var sent = await sender.SendAsync(
            new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: ReplyReferences(m)),
            "unsafe_file", null, ct);
        return sent.Sent ? "told the student which file was refused" : $"refusal reply NOT sent ({sent.BlockedReason})";
    }

    // R6 (T2): no attachment, or attachments we cannot read.
    private async Task<string> ReplyNeedsInfoAsync(InboundMessage m, CancellationToken ct)
    {
        var unreadable = m.Attachments.Count > 0;
        var caseId = SubjectTags.FindCaseId(m.Subject);
        var subject = caseId is not null && await cases.FindAsync(caseId, ct) is { } existing ? ReplySubject(existing.ThreadSubject) : ReplySubject(m.Subject);

        var template = await templates.GetAsync("needs_info", ct);
        var student = await identities.FindAsync(m.FromAddress, ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = subject,
            ["first_name"] = FirstName(student.Name) ?? "",
            ["reason"] = unreadable ? "unreadable" : "no_attachment",
            ["files"] = m.Attachments.Select(a => a.FileName).ToList(),
        });
        var sent = await sender.SendAsync(
            new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: ReplyReferences(m)),
            "needs_info", caseId, ct);
        return sent.Sent ? "asked the sender for a readable transcript" : $"reply NOT sent ({sent.BlockedReason})";
    }

    // R7 (T3): the sender is not in the roster.
    private async Task<string> ReplyUnknownSenderAsync(InboundMessage m, CancellationToken ct)
    {
        var template = await templates.GetAsync("unknown_sender", ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate,
            new Dictionary<string, object?> { ["subject"] = ReplySubject(m.Subject) });
        var sent = await sender.SendAsync(
            new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: ReplyReferences(m)),
            "unknown_sender", null, ct);
        return sent.Sent ? "told the sender to use the registered email" : $"reply NOT sent ({sent.BlockedReason})";
    }

    private async Task<string> FolderPathAsync(string statusKey, CancellationToken ct)
    {
        var all = await folders.GetAllAsync(ct);
        return all.FirstOrDefault(f => f.StatusKey == statusKey)?.FolderPath
            ?? throw new InvalidOperationException($"status_folders has no row for '{statusKey}'.");
    }

    private static List<string> ReplyReferences(InboundMessage m) => [.. m.References, m.MessageId];

    // "Re: " once, however many times the subject already carries it, on a single line.
    private static string ReplySubject(string subject)
    {
        var s = string.Join(' ', subject.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries)).Trim();
        while (s.StartsWith("re:", StringComparison.OrdinalIgnoreCase)) s = s[3..].TrimStart();
        return "Re: " + (s.Length > 200 ? s[..200] : s);
    }

    private static string? FirstName(string? fullName) =>
        fullName?.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault();

    private static string FormatSize(int bytes) => bytes switch
    {
        < 1024 => $"{bytes} bytes",
        < 1024 * 1024 => $"{bytes / 1024.0:0} KB",
        _ => $"{bytes / (1024.0 * 1024):0.0} MB",
    };
}

using System.Globalization;
using TransferAgent.Core.Decisions;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Routing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record CaptureResult(string CaseId, string Outcome, string FolderKey);

// Tasks 6.3 and 6.5. An evaluator's reply to a packet (its token has already been verified):
//  1. the lines are read (regex first; a model only when there is no line to read), checked against the packet and the BU catalogue, and saved as PROPOSED;
//  2. everything proposed is READ BACK to the evaluator, who must reply CONFIRM (corrections replace single lines);
//  3. only CONFIRM makes the decisions final: the courses become APPROVED / ELECTIVE / DENIED, an approval is stored as a reusable BU decision (the next
//     student with the same course gets it applied without anyone being asked), a question is passed to the student, and when nothing is left the case
//     becomes READY_TO_POST.
public sealed class DecisionCapture(
    PacketRepository packets,
    DecisionRepository decisions,
    CourseRepository courses,
    CaseRepository cases,
    IdentityRepository identities,
    CatalogRepository catalog,
    RulesConfigRepository rules,
    EquivalencyRepository equivalencies,
    DocumentRepository documents,
    SyllabusRequestRepository requests,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    ILogger<DecisionCapture> log,
    IDecisionInterpreter? interpreter = null,
    IStatusNotifier? statusNotifier = null,
    LlmUsageRepository? usageLog = null,
    Microsoft.Extensions.Options.IOptions<MailOptions>? mailOptions = null)
{
    public async Task<CaptureResult> HandleAsync(InboundMessage m, CancellationToken ct = default)
    {
        var parsedToken = DecisionToken.Parse(SubjectTags.FindDecisionToken(m.Subject))!;
        var packet = (await packets.GetAsync(parsedToken.PacketId, ct))!;
        var theCase = (await cases.FindAsync(packet.CaseId, ct))!;
        if (packet.Status != "open")
        {
            // correctly signed, so genuine: explain, change nothing
            var message = packet.Status == "decided"
                ? "These decisions were already confirmed, so your reply changed nothing. If something has to change, please contact Credit Evaluation staff."
                : "This packet has been replaced by a newer one (the case changed after it was sent), so your reply changed nothing. Please answer the newest email about this case.";
            var tn = await templates.GetAsync("decision_notice", ct);
            var renderedNotice = TemplateRenderer.Render(tn.SubjectTemplate, tn.TextTemplate, tn.HtmlTemplate, new Dictionary<string, object?>
                { ["subject"] = ReplySubject(m.Subject), ["evaluator_name"] = packet.EvaluatorName ?? "colleague", ["message"] = message, ["case_id"] = theCase.CaseId });
            var notice = await sender.SendAsync(new OutboundMessage(m.FromAddress, renderedNotice.Subject, renderedNotice.Text, renderedNotice.Html, InReplyTo: m.MessageId, References: [.. m.References, m.MessageId]),
                "decision_notice", theCase.CaseId, ct);
            return new(packet.CaseId, $"reply to a packet that is {packet.Status}: nothing changed; {(notice.Sent ? "evaluator told" : "note NOT sent")}", "evaluator_replies");
        }

        var itemRows = await packets.GetItemsAsync(packet.PacketId, ct);
        var rowsById = (await courses.GetForMatchingAsync(packet.CaseId, ct)).ToDictionary(r => r.CourseId);
        var infos = itemRows.Select(i => new PacketItemInfo(i.ItemNo, rowsById[i.CourseId].Code ?? "?", rowsById[i.CourseId].Title, rowsById[i.CourseId].CreditsBu)).ToList();
        var marker = (await rules.GetAllAsync(ct)).FirstOrDefault(r => r.Key == "program.group_c.marker")?.Value ?? "";
        var buCatalog = (await catalog.GetBuCatalogAsync(ct))
            .Select(c => (c.Code, c.Credits, BuOnly: marker.Length > 0 && (c.RequirementType ?? "").Contains(marker, StringComparison.OrdinalIgnoreCase))).ToList();

        var reply = ReplyParser.Parse(m.TextBody);
        if (reply.IsConfirm) return await ConfirmAsync(m, packet, theCase, itemRows, rowsById, infos, ct);

        var lines = reply.Lines;
        var errors = reply.Unreadable.Select(u => $"Could not read: \"{Trim(u)}\"").ToList();
        var fromText = false;
        if (lines.Count == 0 && reply.Unreadable.Count == 0 && interpreter is not null && ReplyParser.OwnText(m.TextBody).Length > 0)
        {
            try
            {
                var read = await interpreter.InterpretAsync(ReplyParser.OwnText(m.TextBody), infos, ct);
                lines = read.Lines;
                if (usageLog is not null && read.Model is not null) await usageLog.RecordAsync(new(packet.CaseId, "interpret", read.Model, read.InputTokens, read.OutputTokens, read.CachedTokens, (int)read.Elapsed.TotalMilliseconds, null), ct);
                fromText = lines.Count > 0;
            }
            catch (Exception ex) when (ex is not OperationCanceledException) { log.LogWarning(ex, "Reading the free-text reply of {Case} failed.", packet.CaseId); }
        }

        var check = ReplyParser.Validate(lines, infos, buCatalog);
        errors.AddRange(check.Errors);
        if (check.Decisions.Count == 0 && errors.Count == 0)
            errors.Add("We could not find a decision in your reply. Answer with one line per course, for example \"C1: APPROVE CAS CS 112\".");
        if (check.Decisions.Count > 0)
            await decisions.SaveProposedAsync(packet.PacketId,
                check.Decisions.Select(d => (itemRows.First(i => i.ItemNo == d.ItemNo).CourseId, d.ItemNo, d.Action.ToString(), d.BuCourse, d.Credits, d.Text)).ToList(),
                fromText ? "llm" : "regex", m.MessageId, ct);

        var proposed = await decisions.GetAsync(packet.PacketId, "proposed", ct);
        var confirmed = await decisions.GetAsync(packet.PacketId, "confirmed", ct);
        var sent = await SendAsync(m, packet, theCase, Describe(proposed, infos), errors, Waiting(infos, proposed, confirmed), final: false, fromText, [], ct);
        return new(packet.CaseId, $"{proposed.Count} decision(s) read ({(fromText ? "free text" : "lines")}), {errors.Count} line(s) not usable; {sent}", "evaluator_replies");
    }

    private async Task<CaptureResult> ConfirmAsync(InboundMessage m, PacketRecord packet, CaseRecord theCase, IReadOnlyList<PacketItem> itemRows,
        IReadOnlyDictionary<long, CourseRepository.CourseMatchRow> rowsById, IReadOnlyList<PacketItemInfo> infos, CancellationToken ct)
    {
        var proposed = await decisions.GetAsync(packet.PacketId, "proposed", ct);
        if (proposed.Count == 0)
        {
            var confirmedBefore = await decisions.GetAsync(packet.PacketId, "confirmed", ct);
            var sentNone = await SendAsync(m, packet, theCase, [], ["There is nothing waiting for confirmation."], Waiting(infos, [], confirmedBefore), final: false, false, [], ct);
            return new(packet.CaseId, $"CONFIRM with nothing to confirm; {sentNone}", "evaluator_replies");
        }

        await decisions.ConfirmAsync(packet.PacketId, ct);
        var notes = new List<string>();
        var applied = new List<DecisionRecord>();
        var student = theCase.BuId is null ? null : await identities.FindByBuIdAsync(theCase.BuId, ct);

        foreach (var d in proposed)
        {
            var row = rowsById[d.CourseId];
            if (row.Status != "WITH_EVALUATOR")
            {
                notes.Add($"C{d.ItemNo} ({row.Code}) was already decided by someone else, so your decision was recorded but not applied.");
                continue;
            }
            applied.Add(d);
            switch (d.Action)
            {
                case "Approve":
                    await courses.SetMatchAsync(d.CourseId, "APPROVED", d.BuCourse, "evaluator", null, null, row.ProgramFlagsJson, ct);
                    if (row.InstitutionId is not null && row.Code is not null)
                    {
                        var hash = await SyllabusHashAsync(theCase.CaseId, d.CourseId, ct);
                        var added = await equivalencies.AddApprovedAsync(row.InstitutionId, CourseCode.Normalise(row.Code), row.Code, row.Title, row.CreditsRaw, d.BuCourse!, d.Credits,
                            packet.EvaluatorEmail, hash, $"approved by {packet.EvaluatorName ?? packet.EvaluatorEmail} for case {theCase.CaseId}", ct);
                        if (added) notes.Add($"{row.Code} is now a standing BU decision: the same course from the same school will be accepted as {d.BuCourse} without asking again.");
                    }
                    break;
                case "Elective": await courses.SetStatusAsync(d.CourseId, "ELECTIVE", ct); break;
                case "Deny": await courses.SetStatusAsync(d.CourseId, "DENIED", ct); break;
                default:
                    await courses.SetStatusAsync(d.CourseId, "INFO_REQUESTED", ct);
                    if (student?.Email is not null) await AskStudentAsync(theCase, student, row, d.Text ?? "", ct);
                    break;
            }
        }

        var confirmed = await decisions.GetAsync(packet.PacketId, "confirmed", ct);
        if (itemRows.All(i => confirmed.Any(c => c.ItemNo == i.ItemNo))) await decisions.MarkPacketDecidedAsync(packet.PacketId, ct);

        var all = await courses.GetForMatchingAsync(packet.CaseId, ct);
        var pending = all.Count(r => r.Status is "AWAITING_SYLLABUS" or "SYLLABUS_RECEIVED" or "MAYBE" or "MATCH_PROPOSED" or "WITH_EVALUATOR");
        var asked = all.Count(r => r.Status == "INFO_REQUESTED");
        var (status, folder) = pending == 0 && asked == 0 ? ("READY_TO_POST", "ready_to_post") : pending == 0 ? ("AWAITING_STUDENT", "decision_received") : ("DECISION_RECEIVED", "decision_received");
        await cases.SetStatusAsync(packet.CaseId, status, ct);
        // the student hears about it (an INFO question goes to them on its own, so it does not also get a status update)
        var statusNote = statusNotifier is not null && applied.Any(d => d.Action != "Info") ? $"; {(await statusNotifier.SendAsync(packet.CaseId, "decision", false, ct)).Summary}" : "";
        if (status == "READY_TO_POST") notes.Add("Every course of this student is now decided. Credit Evaluation staff will post the credit.");

        var sent = await SendAsync(m, packet, theCase, Describe(proposed, infos), [], Waiting(infos, [], confirmed), final: true, false, notes, ct);
        return new(packet.CaseId, $"{applied.Count} decision(s) confirmed and applied; case {status}; {sent}{statusNote}", folder);
    }

    private async Task<string?> SyllabusHashAsync(string caseId, long courseId, CancellationToken ct)
    {
        var received = (await requests.GetReceivedAsync(caseId, ct)).FirstOrDefault(r => r.CourseId == courseId);
        if (received?.DocId is null) return null;
        return (await documents.GetStoredAsync(caseId, ct)).FirstOrDefault(d => d.DocId == received.DocId)?.Sha256;
    }

    private async Task AskStudentAsync(CaseRecord theCase, SenderIdentity student, CourseRepository.CourseMatchRow row, string question, CancellationToken ct)
    {
        var t = await templates.GetAsync("student_question", ct);
        var rendered = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = theCase.ThreadSubject, ["first_name"] = student.Name?.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "",
            ["course"] = $"{row.Code} {row.Title}".Trim(), ["question"] = question, ["case_id"] = theCase.CaseId,
        });
        var refs = new List<string>();
        if (!string.IsNullOrWhiteSpace(theCase.StudentMessageId)) refs.Add(theCase.StudentMessageId);
        if (!string.IsNullOrWhiteSpace(theCase.ReceiptMessageId)) refs.Add(theCase.ReceiptMessageId);
        await sender.SendAsync(new OutboundMessage(student.Email!, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: theCase.ReceiptMessageId ?? theCase.StudentMessageId, References: refs), "student_question", theCase.CaseId, ct);
    }

    private async Task<string> SendAsync(InboundMessage m, PacketRecord packet, CaseRecord theCase, IReadOnlyList<IReadOnlyDictionary<string, object?>> decisionLines, IReadOnlyList<string> errors,
        IReadOnlyList<string> waiting, bool final, bool fromText, IReadOnlyList<string> notes, CancellationToken ct)
    {
        var t = await templates.GetAsync("decision_confirm", ct);
        var rendered = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = ReplySubject(m.Subject), ["evaluator_name"] = packet.EvaluatorName ?? "colleague", ["case_id"] = theCase.CaseId,
            ["decisions"] = decisionLines, ["errors"] = errors, ["waiting"] = waiting, ["final"] = final, ["from_text"] = fromText, ["notes"] = notes,
            ["mailto_confirm"] = mailOptions is null || final ? "" : MailtoLink.Build(mailOptions.Value.User, ReplySubject(m.Subject), "CONFIRM"),
        });
        var outcome = await sender.SendAsync(new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: [.. m.References, m.MessageId]),
            final ? "decision_recorded" : "decision_confirm", theCase.CaseId, ct);
        return outcome.Sent ? (final ? "recorded note sent" : "read-back sent") : $"email NOT sent ({outcome.BlockedReason})";
    }

    private static List<IReadOnlyDictionary<string, object?>> Describe(IReadOnlyList<DecisionRecord> list, IReadOnlyList<PacketItemInfo> infos) =>
        list.OrderBy(d => d.ItemNo).Select(d =>
        {
            var item = infos.FirstOrDefault(i => i.ItemNo == d.ItemNo);
            var text = d.Action switch
            {
                "Approve" => $"APPROVE {d.BuCourse}" + (d.Credits is { } c ? $" ({c.ToString("0.##", CultureInfo.InvariantCulture)} BU credits)" : ""),
                "Elective" => $"ELECTIVE credit, {d.Credits?.ToString("0.##", CultureInfo.InvariantCulture)} credits, no BU equivalent",
                "Deny" => "NO CREDIT" + (string.IsNullOrWhiteSpace(d.Text) ? "" : $" (reason: {d.Text})"),
                _ => $"QUESTION for the student: \"{d.Text}\"",
            };
            var tone = d.Action switch { "Approve" => "green", "Elective" => "amber", "Deny" => "red", _ => "slate" };
            return (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?> { ["label"] = $"C{d.ItemNo}", ["course"] = $"{item?.Code} {item?.Title}".Trim(), ["text"] = text, ["tone"] = tone };
        }).ToList();

    private static List<string> Waiting(IReadOnlyList<PacketItemInfo> infos, IReadOnlyList<DecisionRecord> proposed, IReadOnlyList<DecisionRecord> confirmed) =>
        infos.Where(i => !proposed.Any(p => p.ItemNo == i.ItemNo) && !confirmed.Any(c => c.ItemNo == i.ItemNo)).Select(i => $"C{i.ItemNo}: {i.Code} {i.Title}".Trim()).ToList();

    private static string Trim(string s) => s.Length > 120 ? s[..120] + "..." : s;

    private static string ReplySubject(string subject)
    {
        var s = string.Join(' ', subject.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries)).Trim();
        while (s.StartsWith("re:", StringComparison.OrdinalIgnoreCase)) s = s[3..].TrimStart();
        return "Re: " + (s.Length > 250 ? s[..250] : s);
    }
}

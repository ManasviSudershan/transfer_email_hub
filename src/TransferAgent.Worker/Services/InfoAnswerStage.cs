using TransferAgent.Core.Decisions;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record InfoAnswerResult(string Summary, string FolderKey);

// The other half of the evaluator's INFO decision: the student answers the question (text, files, or both). The answer is kept with the course(s) that were
// waiting for it, the student is thanked, the course(s) go back to the evaluator in a NEW packet (the old one is superseded) that shows the answer, and
// the answer files are attached. Nothing here decides anything.
public sealed class InfoAnswerStage(
    CourseRepository courses,
    CaseRepository cases,
    InfoAnswerRepository answers,
    DocumentRepository documents,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    IPacketDispatcher packets,
    ILogger<InfoAnswerStage> log)
{
    public async Task<bool> WaitingAsync(string caseId, CancellationToken ct = default) =>
        (await courses.GetForMatchingAsync(caseId, ct)).Any(r => r.Status == "INFO_REQUESTED");

    public async Task<InfoAnswerResult> ReceiveAsync(CaseRecord theCase, string? firstName, InboundMessage m, IReadOnlyList<ReviewDocument> docs, CancellationToken ct = default)
    {
        var waiting = (await courses.GetForMatchingAsync(theCase.CaseId, ct)).Where(r => r.Status == "INFO_REQUESTED").ToList();
        var text = ReplyParser.OwnText(m.TextBody);
        if (waiting.Count == 0) return new("no question is waiting for an answer", "human_review");
        if (text.Length == 0 && docs.Count == 0) return new("the reply has no text and no file, so it was not treated as an answer", "human_review");

        foreach (var r in waiting) await answers.AddAsync(theCase.CaseId, r.CourseId, m.MessageId, text.Length > 0 ? text : null, ct);
        foreach (var d in docs) await documents.SetKindAsync(d.DocId, "info_answer", ct);
        foreach (var r in waiting) await courses.SetStatusAsync(r.CourseId, "MATCH_PROPOSED", ct);
        await cases.SetStatusAsync(theCase.CaseId, "READY_FOR_EVALUATOR", ct);

        var t = await templates.GetAsync("info_received", ct);
        var rendered = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = theCase.ThreadSubject, ["first_name"] = firstName ?? "", ["case_id"] = theCase.CaseId,
            ["course"] = string.Join(" and ", waiting.Select(r => $"{r.Code} {r.Title}".Trim())),
        });
        var ack = await sender.SendAsync(new OutboundMessage(m.FromAddress, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: m.MessageId, References: [.. m.References, m.MessageId]), "info_received", theCase.CaseId, ct);
        if (!ack.Sent) log.LogWarning("Thank-you for the answer on {Case} was not sent: {Reason}", theCase.CaseId, ack.BlockedReason);

        var dispatch = await packets.RunForCaseAsync(theCase.CaseId, ct);
        return new($"answer kept for {waiting.Count} course(s) ({docs.Count} file(s)); {(ack.Sent ? "student thanked" : "thank-you NOT sent")}; evaluators: {dispatch.Summary}", "with_evaluator");
    }
}

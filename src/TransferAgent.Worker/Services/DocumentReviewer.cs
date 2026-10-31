using System.Text.Json;
using TransferAgent.Agents;
using TransferAgent.Agents.Documents;
using TransferAgent.Core.Parsing;
using TransferAgent.Core.Rules;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public enum AnalysisKind { Text, Scanned, Unsupported }

// What reading one document produced. Transcript is null when the text could not be turned into anything.
// EffectiveCalendar is what the document says, or (only for a staff-verified format) what is remembered about the school.
public sealed record DocumentAnalysis(
    AnalysisKind Kind,
    ParsedTranscript? Transcript,
    ParseReport? Report,
    string? EffectiveCalendar = null,
    int? FormatId = null,
    string? InstitutionId = null,
    ParseUsage? Usage = null);

// Reads a document and parses it. Behind an interface so the review logic can be tested without calling the model.
public interface IDocumentAnalyzer
{
    Task<DocumentAnalysis> AnalyzeAsync(byte[] content, string fileName, string sha256, CancellationToken ct = default);
}

// PDFs with a text layer are read and parsed (with the format memory); scans and photos wait for the vision path (3.6);
// Word files wait for their reader (3.9).
public sealed class LiveDocumentAnalyzer(FormatMemory memory) : IDocumentAnalyzer
{
    public async Task<DocumentAnalysis> AnalyzeAsync(byte[] content, string fileName, string sha256, CancellationToken ct = default)
    {
        var extension = Path.GetExtension(fileName).ToLowerInvariant();
        if (extension != ".pdf") return new(AnalysisKind.Unsupported, null, null);

        var extraction = await PdfTextExtractor.ExtractAsync(content, ct);
        if (!extraction.Success) return new(AnalysisKind.Text, null, null);
        if (extraction.LooksScanned) return new(AnalysisKind.Scanned, null, null);

        var result = await memory.ParseAsync(extraction.Text, sha256, ct);
        return new(AnalysisKind.Text, result.Outcome.Transcript, result.Report, result.EffectiveCalendar, result.Format?.FormatId, result.Format?.InstitutionId, result.Outcome.Usage);
    }
}

public sealed record ReviewDocument(long DocId, string FileName, byte[] Content, string Sha256);

public sealed record ReviewStudent(string Name, string Email, string? StartTerm, string? Program = null);

// FolderKey is the status_folders key the original email should be filed in; CaseStatus is what the case becomes.
public sealed record ReviewOutcome(string FolderKey, string CaseStatus, string Summary, bool ReplySent, bool Deferred, int CoursesSaved);

// Task 3.8 and 3.12. After the receipt, every stored document is read, parsed and checked: is it a transcript, is it THIS student's, can it be read?
// A document that passes has its courses saved (as printed) and each one run through the rules. A document that fails is held and the student is
// told exactly why; one that needs a person goes to 98-Human-Review. Nothing from a document that appears to belong to someone else is kept.
public sealed class DocumentReviewer(
    IDocumentAnalyzer analyzer,
    DocumentRepository documents,
    CaseRepository cases,
    CourseRepository courses,
    RulesConfigRepository rules,
    EquivalencyStage equivalency,
    SyllabusRequestStage syllabusRequests,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    TimeProvider clock,
    ILogger<DocumentReviewer> log,
    IStatusNotifier? statusNotifier = null,
    LlmUsageRepository? usageLog = null)
{
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    // replacement: the documents arrived later, on a case that already exists (a corrected or extra transcript). They are judged like the first ones, and when
    // one verifies, the earlier documents the student was asked to replace (wrong name, not a transcript, no courses) are marked superseded. Documents that
    // need a person for another reason (scan, Word file, unclear) keep the case with a person.
    public async Task<ReviewOutcome> ReviewAsync(CaseRecord theCase, ReviewStudent student, IReadOnlyList<ReviewDocument> docs, CancellationToken ct = default, bool replacement = false)
    {
        var verdicts = new List<(ReviewDocument Doc, ContentVerdict Verdict)>();
        var deferred = 0;
        var saved = 0;
        RulesConfig? config = null;

        foreach (var doc in docs)
        {
            try
            {
                var a = await analyzer.AnalyzeAsync(doc.Content, doc.FileName, doc.Sha256, ct);
                if (a.Usage is { } u && usageLog is not null)
                    await usageLog.RecordAsync(new(theCase.CaseId, "parse", u.Model, u.InputTokens, u.OutputTokens, u.CachedTokens, (int)u.Latency.TotalMilliseconds, doc.FileName), ct);
                var verdict = a.Kind == AnalysisKind.Unsupported
                    ? ContentCheck.NotReadableYet(doc.FileName)
                    : ContentCheck.Evaluate(doc.FileName, a.Kind == AnalysisKind.Scanned, a.Transcript, a.Report, student.Name);
                await documents.SetContentAsync(doc.DocId, StatusOf(verdict.Outcome), verdict.Passed ? null : verdict.InternalReason, ct);
                verdicts.Add((doc, verdict));

                // Courses are kept only when the document may be kept (Retain), and flagged values are kept flagged, never guessed.
                if (verdict.Retain && a.Transcript is { Courses.Count: > 0 })
                {
                    config ??= await rules.LoadAsync(ct);
                    saved += await SaveCoursesAsync(theCase, doc, a, student, config, ct);
                }
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                // The model or the network failed: do not hold or reject anything because of a fault of ours.
                deferred++;
                log.LogWarning(ex, "Content check of {File} in {Case} failed; it will be retried.", doc.FileName, theCase.CaseId);
                await documents.SetContentAsync(doc.DocId, "check_failed", ex.GetType().Name, ct);
            }
        }

        var failing = verdicts.Where(v => !v.Verdict.Passed).ToList();
        var passed = verdicts.Count - failing.Count;
        var needsPerson = failing.Any(v => v.Verdict.NeedsPerson);
        var askStudent = failing.Any(v => v.Verdict.AskStudent);

        if (replacement)
        {
            var batch = docs.Select(d => d.DocId).ToHashSet();
            var earlier = (await documents.GetStoredAsync(theCase.CaseId, ct)).Where(d => !batch.Contains(d.DocId)).ToList();
            passed += earlier.Count(d => d.ContentStatus == "verified");
            var unresolved = 0;
            foreach (var d in earlier)
            {
                var replaceable = d.ContentStatus is "name_mismatch" or "name_missing" or "name_uncertain" or "not_a_transcript" or "no_courses";
                if (replaceable && verdicts.Any(v => v.Verdict.Passed))
                    await documents.SetContentAsync(d.DocId, "superseded", $"{d.ContentStatus}; replaced by a verified document", ct);
                else if (d.ContentStatus is not null and not "verified" and not "superseded")
                    unresolved++;   // anything else still open among the earlier documents keeps the case with a person
            }
            if (unresolved > 0) needsPerson = true;
        }

        // Held for a person beats held for the student; with no usable document left the student is asked; otherwise the case goes on.
        var (folder, status) = needsPerson ? ("human_review", "HUMAN_REVIEW")
            : passed == 0 && askStudent ? ("needs_info", "NEEDS_INFO")
            : passed > 0 ? ("intake", "PARSED")
            : ("intake", "INTAKE");
        // A person's hold stays until a person releases it: reviewing other documents of the case later must not undo it.
        if (theCase.Status == "HUMAN_REVIEW" && !replacement) (folder, status) = ("human_review", "HUMAN_REVIEW");
        if (status != theCase.Status) await cases.SetStatusAsync(theCase.CaseId, status, ct);

        // Task 4.1: look for decisions BU already made, once the courses are saved and no person is holding the case.
        var lookup = "";
        if (saved > 0 && status is "PARSED" or "MATCHING")
        {
            var stage = await equivalency.RunAsync(theCase.CaseId, student.Program, status, ct);
            status = stage.CaseStatus;
            lookup = $", {stage.Summary}";

            // every course was already decided by BU: tell the student now (they would otherwise have only the receipt)
            if (status == "READY_TO_POST")
            {
                if (folder == "intake") folder = "ready_to_post";
                if (statusNotifier is not null) lookup += $", {(await statusNotifier.SendAsync(theCase.CaseId, "official", false, ct)).Summary}";
            }

            // Task 4.2: ask for the syllabus of every course that is still a Maybe, in one email.
            if (status == "MATCHING")
            {
                var request = await syllabusRequests.RunAsync(theCase, student, ct);
                lookup += $", {request.Summary}";
                if (request.Sent) { status = "AWAITING_SYLLABUS"; if (folder == "intake") folder = "awaiting_syllabus"; }
            }
        }

        var sent = false;
        var messages = failing.Where(v => v.Verdict.StudentMessage.Length > 0).Select(v => v.Verdict.StudentMessage).ToList();
        if (messages.Count > 0)
        {
            var first = student.Name.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault();
            var t = await templates.GetAsync("document_issues", ct);
            var rendered = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, new Dictionary<string, object?>
            {
                ["subject"] = theCase.ThreadSubject,
                ["first_name"] = first ?? "",
                ["case_id"] = theCase.CaseId,
                ["items"] = messages.Select(m => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?> { ["message"] = m }).ToList(),
                ["ask_student"] = askStudent,
                ["needs_person"] = needsPerson,
            });
            var references = new List<string>();
            if (!string.IsNullOrWhiteSpace(theCase.StudentMessageId)) references.Add(theCase.StudentMessageId);
            if (!string.IsNullOrWhiteSpace(theCase.ReceiptMessageId)) references.Add(theCase.ReceiptMessageId);
            var outcome = await sender.SendAsync(
                new OutboundMessage(student.Email, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: theCase.ReceiptMessageId ?? theCase.StudentMessageId, References: references),
                "document_issues", theCase.CaseId, ct);
            sent = outcome.Sent;
        }

        var summary = $"{passed} document(s) verified, {failing.Count} held ({string.Join(", ", failing.Select(v => v.Verdict.Outcome).Distinct())}), {saved} course(s) saved{lookup}{(deferred > 0 ? $", {deferred} check(s) deferred" : "")}";
        return new ReviewOutcome(folder, status, summary, sent, deferred > 0, saved);
    }

    // Saves every course of the document exactly as printed, runs the rules on each, and stores the outcome with its plain-English reasons.
    private async Task<int> SaveCoursesAsync(CaseRecord theCase, ReviewDocument doc, DocumentAnalysis a, ReviewStudent student, RulesConfig config, CancellationToken ct)
    {
        var t = a.Transcript!;
        var today = DateOnly.FromDateTime(clock.GetUtcNow().UtcDateTime);
        var calendar = a.EffectiveCalendar ?? t.Calendar;
        // A document that never names its credit system: the pattern of its terms may settle it (disclosed on every row as an assumption).
        string? assumed = null;
        if (calendar.Equals("unknown", StringComparison.OrdinalIgnoreCase)
            && CalendarInference.Infer(t.Courses.Select(c => c.Term), t.Courses.Select(c => c.Credits), out var why) is { } inferred)
        { calendar = inferred; assumed = why; }
        var rows = new List<CourseRow>();

        for (var i = 0; i < t.Courses.Count; i++)
        {
            var c = t.Courses[i];
            var flags = (a.Report?.Flags ?? []).Where(f => f.CourseIndex == i + 1).ToList();
            var kind = c.Source switch { "transfer" => CourseKind.TransferredIn, "exam" => CourseKind.ExamCredit, _ => CourseKind.Regular };
            var rule = RulesEngine.Evaluate(new CourseInput(c.Code, c.Title, c.Credits, c.CreditsEarned, c.Grade, c.Result, calendar, kind), new StudentInput(student.StartTerm), today, config);

            // A value that failed its check is kept as printed but never trusted: at least a person looks at the row.
            var outcome = rule.Eligibility;
            var reasons = rule.Reasons.ToList();
            if (assumed is not null) reasons.Add(assumed);
            if (flags.Any(f => f.Severity == FlagSeverity.Review))
            {
                if (outcome == Eligibility.Eligible) outcome = Eligibility.NeedsReview;
                reasons.AddRange(flags.Where(f => f.Severity == FlagSeverity.Review).Select(f => $"A value on this row did not pass its check ({f.Field}: {f.Reason}), so a person will look at it."));
            }

            rows.Add(new CourseRow(
                theCase.CaseId, doc.DocId, i + 1, a.InstitutionId, a.FormatId, c.Code, c.Title, c.Credits, c.CreditsEarned, calendar, c.Grade, c.Result, c.Term,
                JsonSerializer.Serialize(c.Confidence, Json),
                flags.Count == 0 ? null : JsonSerializer.Serialize(flags.Select(f => new { f.Field, f.Reason, Severity = f.Severity.ToString() }), Json),
                OutcomeName(outcome), rule.BuCredits, JsonSerializer.Serialize(reasons), JsonSerializer.Serialize(rule.Notes), rule.EvaluatorConfirms));
        }

        await courses.ReplaceForDocumentAsync(doc.DocId, rows, ct);
        return rows.Count;
    }

    public static string OutcomeName(Eligibility e) => e switch
    {
        Eligibility.Eligible => "eligible",
        Eligibility.NeedsReview => "needs_review",
        Eligibility.NotEligible => "not_eligible",
        Eligibility.NoCredit => "no_credit",
        _ => "pending_final_grade",
    };

    private static string StatusOf(ContentOutcome o) => o switch
    {
        ContentOutcome.Pass => "verified",
        ContentOutcome.NotATranscript => "not_a_transcript",
        ContentOutcome.NoCourses => "no_courses",
        ContentOutcome.Scanned => "scanned",
        ContentOutcome.NotReadableYet => "not_readable_yet",
        ContentOutcome.SchoolUnknown => "school_unknown",
        ContentOutcome.NameMissing => "name_missing",
        ContentOutcome.NameUncertain => "name_uncertain",
        ContentOutcome.NameMismatch => "name_mismatch",
        _ => "needs_looking_at",
    };
}

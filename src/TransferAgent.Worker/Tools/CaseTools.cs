using System.Text.Json;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// Looking at a case, and retrying the content check of documents that could not be checked because of a fault of ours (model down, network).
public sealed class CaseTools(
    CaseRepository cases,
    IdentityRepository identities,
    DocumentRepository documents,
    CourseRepository courses,
    IFileStore files,
    DocumentReviewer reviewer,
    MatchRepository? matchRepository = null)
{
    // Re-runs the review for documents that were never checked or whose check failed. Documents that already have a result are left alone,
    // so a retry never sends the student a second notice about something already reported.
    public async Task<string> RetryAsync(string caseId, CancellationToken ct = default)
    {
        var theCase = await cases.FindAsync(caseId, ct);
        if (theCase is null) return $"No case {caseId}.";
        var student = await identities.FindByBuIdAsync(theCase.BuId, ct);
        if (student is null) return $"The student of {caseId} is not in the roster.";

        var pending = await documents.GetPendingReviewAsync(caseId, ct);
        if (pending.Count == 0) return $"{caseId}: no document is waiting for a check.";

        var docs = new List<ReviewDocument>();
        foreach (var d in pending) docs.Add(new ReviewDocument(d.DocId, d.FileName, await files.ReadAsync(d.Path, ct), d.Sha256));

        var review = await reviewer.ReviewAsync(theCase, new ReviewStudent(student.Name ?? "", student.Email ?? "", student.StartTerm, student.Program), docs, ct,
            replacement: theCase.Status == "HUMAN_REVIEW");   // a held case: a verified document replaces the problem ones that the student was asked to replace
        return $"{caseId}: {review.Summary}. Case status: {review.CaseStatus}.";
    }

    public async Task<string> DescribeAsync(string caseId, CancellationToken ct = default)
    {
        var theCase = await cases.FindAsync(caseId, ct);
        if (theCase is null) return $"No case {caseId}.";

        var lines = new List<string> { $"{theCase.CaseId}  status {theCase.Status}  student {theCase.BuId}  subject \"{theCase.ThreadSubject}\"", "Documents:" };
        foreach (var d in await documents.GetStoredAsync(caseId, ct))
            lines.Add($"  {d.FileName}  [{d.ContentStatus ?? "not checked yet"}]{(d.ContentReason is null ? "" : "  " + d.ContentReason)}");

        lines.Add("Courses:");
        var rows = await courses.GetByCaseAsync(caseId, ct);
        var matches = (await courses.GetForMatchingAsync(caseId, ct)).ToDictionary(m => (m.DocId, m.RowNo));
        var recommendations = matchRepository is null ? new Dictionary<long, CourseMatchRecord>() : (await matchRepository.GetByCaseAsync(caseId, ct)).ToDictionary(r => r.CourseId);
        if (rows.Count == 0) lines.Add("  none saved");
        foreach (var c in rows)
        {
            var m = matches.GetValueOrDefault((c.DocId, c.RowNo));
            lines.Add($"  {c.Code,-10} {c.Calendar,-9} {c.CreditsRaw,5:0.##} cr  {c.Grade,-3} {c.Term,-24} -> {c.RuleOutcome,-12} BU credits {(c.CreditsBu?.ToString("0.00") ?? "-"),5}  {m?.Status ?? "PARSED",-8} {(m?.BuCourse is null ? "" : "= " + m.BuCourse)}{(c.EvaluatorConfirms ? "  (evaluator confirms)" : "")}");
            foreach (var reason in JsonSerializer.Deserialize<List<string>>(c.RuleReasonsJson) ?? []) lines.Add($"        - {reason}");
            if (m is not null && recommendations.TryGetValue(m.CourseId, out var rec)) lines.AddRange(DescribeRecommendation(rec));
        }
        return string.Join(Environment.NewLine, lines);
    }

    // What an evaluator would be shown for a course: the recommendation, why, the checks that changed it, and the quoted evidence.
    private static IEnumerable<string> DescribeRecommendation(CourseMatchRecord r)
    {
        yield return $"        => recommendation: {r.Kind}{(r.BuCourse is null ? "" : " " + r.BuCourse)}  ({r.Confidence} confidence, {r.Source}{(r.ClosestCourse is null ? "" : ", closest " + r.ClosestCourse)})";
        if (!string.IsNullOrWhiteSpace(r.Summary)) yield return $"           {r.Summary}";
        using var doc = JsonDocument.Parse(r.DecisionJson);
        if (doc.RootElement.TryGetProperty("adjustments", out var adj))
            foreach (var a in adj.EnumerateArray()) yield return $"           ! {a.GetString()}";
        if (!doc.RootElement.TryGetProperty("assessments", out var assessments)) yield break;
        foreach (var a in assessments.EnumerateArray().Where(a => a.GetProperty("verified_overlap").GetArrayLength() > 0).Take(2))
        {
            yield return $"           {a.GetProperty("bu_course").GetString()}: {a.GetProperty("coverage").GetDecimal():P0} covered, {a.GetProperty("verified_overlap").GetArrayLength()} verified overlap(s), level {a.GetProperty("level_check").GetString()}";
            foreach (var o in a.GetProperty("verified_overlap").EnumerateArray().Take(2))
                yield return $"             \"{o.GetProperty("student_quote").GetString()}\"  ~  \"{o.GetProperty("bu_quote").GetString()}\"";
        }
    }
}

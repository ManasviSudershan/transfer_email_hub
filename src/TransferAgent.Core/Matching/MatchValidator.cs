using System.Text.RegularExpressions;
using TransferAgent.Core.Equivalency;

namespace TransferAgent.Core.Matching;

// Tasks 5.2 - 5.4. The model proposes; this code disposes. Everything the model says is checked before anyone sees it:
//  - it may only name BU courses it was offered (never a made-up one, never a BU-only course: those are filtered out before it is asked);
//  - every quote must really appear in the student's syllabus and in that BU course's syllabus, or it is dropped;
//  - "equivalent" needs enough verified evidence, enough coverage of the BU course, and enough credits; otherwise it becomes an elective
//    (no forced matches), with the reason spelled out;
//  - text in the student's syllabus that tries to instruct the model lowers confidence and is flagged.
// The result is a recommendation with evidence, never a decision.
public static partial class MatchValidator
{
    public static MatchDecision Validate(ModelMatch model, MatchInput input, MatchSettings settings)
    {
        var adjustments = new List<string>();
        var known = input.Candidates.ToDictionary(c => CourseCode.Normalise(c.Code), c => c);
        var student = Norm(input.StudentText);

        // 1. keep only assessments of offered courses, and only quotes that are really in the documents
        var assessments = new List<VerifiedAssessment>();
        foreach (var a in model.Candidates)
        {
            if (!known.TryGetValue(CourseCode.Normalise(a.BuCourse), out var cand)) { adjustments.Add($"The model assessed {a.BuCourse}, which was not offered; ignored."); continue; }
            var bu = Norm(cand.FullText);
            var ok = a.Overlap.Where(o => Real(o.StudentQuote, student) && Real(o.BuQuote, bu)).ToList();
            var coverage = Math.Clamp(a.Coverage, 0m, 1m);
            var rejected = a.Overlap.Where(o => !ok.Contains(o)).Select(o => (Real(o.StudentQuote, student) ? "" : "student: " + o.StudentQuote) + (Real(o.BuQuote, bu) ? "" : " | bu: " + o.BuQuote)).ToList();
            assessments.Add(new(cand.Code, ok, a.Overlap.Count - ok.Count, a.Gaps, a.LevelCheck, coverage, a.Verdict, rejected));
        }
        var dropped = assessments.Sum(a => a.DroppedQuotes);
        if (dropped > 0) adjustments.Add($"{dropped} quote(s) from the model could not be found in the documents and were removed.");

        VerifiedAssessment? Of(string? code) => code is null ? null : assessments.FirstOrDefault(a => CourseCode.Normalise(a.BuCourse) == CourseCode.Normalise(code));
        var best = assessments.OrderByDescending(a => a.VerifiedOverlap.Count >= 1 ? a.Coverage : -1).ThenByDescending(a => a.VerifiedOverlap.Count).FirstOrDefault(a => a.VerifiedOverlap.Count >= 1);

        var kind = model.Recommendation.Trim().ToLowerInvariant() switch
        {
            "equivalent" => MatchKind.Equivalent, "combined" => MatchKind.Combined, "elective" => MatchKind.Elective, "no_credit" => MatchKind.NoCredit, _ => MatchKind.NeedsReview,
        };
        string? chosen = null;
        var combined = new List<string>();
        var reasons = model.Reasons.Where(r => !string.IsNullOrWhiteSpace(r)).ToList();

        if (kind == MatchKind.Equivalent)
        {
            var a = Of(model.BuCourse);
            if (a is null) { kind = MatchKind.Elective; adjustments.Add("The model's chosen course was not one of the offered BU courses, so no equivalent is proposed."); }
            else if (a.VerifiedOverlap.Count < settings.MinEvidence) { kind = MatchKind.Elective; adjustments.Add($"Only {a.VerifiedOverlap.Count} verified overlap(s) with {a.BuCourse} (at least {settings.MinEvidence} needed), so no equivalent is proposed."); }
            else if (a.Coverage < settings.MinCoverage) { kind = MatchKind.Elective; adjustments.Add($"The syllabus covers about {Percent(a.Coverage)} of {a.BuCourse} (at least {Percent(settings.MinCoverage)} needed), so no equivalent is proposed."); }
            else if (!string.Equals(a.Verdict, "equivalent", StringComparison.OrdinalIgnoreCase)) { kind = MatchKind.Elective; adjustments.Add($"The model's own verdict on {a.BuCourse} was \"{a.Verdict}\", not equivalent."); }
            else
            {
                chosen = a.BuCourse;
                var bu = known[CourseCode.Normalise(a.BuCourse)];
                if (input.StudentBuCredits is { } have && bu.Credits is { } need && have < need)
                {
                    kind = MatchKind.Elective;
                    chosen = null;
                    adjustments.Add($"The content matches {a.BuCourse}, but the course carries {have:0.##} BU credits and {a.BuCourse} is {need:0.##}, so it cannot be a full equivalent; an evaluator may still approve it.");
                }
            }
        }
        else if (kind == MatchKind.Combined)
        {
            var codes = model.CombinedWith.Append(model.BuCourse ?? "").Where(c => c.Length > 0).Select(c => Of(c)).Where(a => a is { VerifiedOverlap.Count: >= 1 }).Select(a => a!.BuCourse).Distinct().ToList();
            if (codes.Count >= 2) combined = codes;
            else { kind = MatchKind.Elective; adjustments.Add("A combination of courses needs verified evidence for at least two BU courses; proposed as an elective instead."); }
        }

        // Elective and no credit never name an equivalent; the closest course is kept for the evaluator as information only.
        var closest = kind is MatchKind.Elective or MatchKind.NoCredit or MatchKind.NeedsReview ? (best?.BuCourse) : null;
        if (kind == MatchKind.Equivalent) closest = null;
        if (kind == MatchKind.Elective && closest is null && model.BuCourse is not null && Of(model.BuCourse) is { VerifiedOverlap.Count: >= 1 } m) closest = m.BuCourse;

        // 2. confidence: the model's own band, lowered by what the checks found
        var band = model.Confidence.Trim().ToLowerInvariant() switch { "high" => Band.High, "medium" => Band.Medium, _ => Band.Low };
        if (kind == MatchKind.Equivalent)
        {
            var a = Of(chosen)!;
            var strong = a.Coverage >= 0.8m && a.VerifiedOverlap.Count >= 3 && adjustments.Count == 0;
            band = (Band)Math.Min((int)band, strong ? (int)Band.High : (int)Band.Medium);
        }
        else if (adjustments.Count > 0 || kind == MatchKind.NeedsReview) band = Band.Low;
        if (input.InjectionSuspected)
        {
            band = Band.Low;
            adjustments.Add("The syllabus contains wording that tries to instruct the reader (for example to approve the course). It was ignored; please read the syllabus yourself.");
        }

        return new(kind, chosen, closest, combined, band, model.Summary, reasons, adjustments, assessments, input.InjectionSuspected);
    }

    // A quote is real when it is long enough to mean something and its words appear in the document in the same order, ignoring case, spacing and
    // punctuation. A few foreign words may sit between them: a PDF puts a neighbouring table column inside a wrapped sentence, and a quote that
    // reads straight across it must still count. Every word of the quote has to be there; nothing is paraphrased.
    private const int MaxGap = 8;

    private static bool Real(string quote, string normalisedDocument)
    {
        var q = Norm(quote);
        if (q.Length < 6) return false;
        if (normalisedDocument.Contains(q, StringComparison.Ordinal)) return true;

        var words = q.Split(' ');
        if (words.Length < 4) return false;   // a short phrase must match exactly; only a longer sentence may be split by a column
        var doc = normalisedDocument.Split(' ');
        for (var start = 0; start < doc.Length; start++)
        {
            if (doc[start] != words[0]) continue;
            var pos = start;
            var ok = true;
            for (var i = 1; i < words.Length && ok; i++)
            {
                var found = -1;
                for (var j = pos + 1; j <= Math.Min(pos + 1 + MaxGap, doc.Length - 1); j++) if (doc[j] == words[i]) { found = j; break; }
                if (found < 0) ok = false; else pos = found;
            }
            if (ok) return true;
        }
        return false;
    }

    // "40%" on every machine: the {:P0} format follows the machine's culture and gives "40 %" on a Linux server.
    private static string Percent(decimal share) => Math.Round(share * 100, MidpointRounding.AwayFromZero).ToString("0", System.Globalization.CultureInfo.InvariantCulture) + "%";

    public static string Norm(string? s) => s is null ? "" : Spaces().Replace(NotWord().Replace(s.ToLowerInvariant(), " "), " ").Trim();

    [GeneratedRegex(@"[^\p{L}\p{N}]+")] private static partial Regex NotWord();
    [GeneratedRegex(@"\s+")] private static partial Regex Spaces();
}

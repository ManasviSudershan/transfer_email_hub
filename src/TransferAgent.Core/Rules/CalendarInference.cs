using System.Text.RegularExpressions;

namespace TransferAgent.Core.Rules;

// Many transcripts never say "semester" or "quarter". When the document is silent and no staff-verified format exists, the terms themselves are strong evidence:
// a school that prints Fall AND Spring terms but never a Winter term, a quarter or trimester number, is on semesters. Anything less clear stays "unknown"
// (a person decides), so this never guesses on thin evidence. The result is always disclosed to the evaluator as an assumption.
public static class CalendarInference
{
    private static readonly Regex Season = new(@"\b(fall|autumn|spring|summer|winter)\b|\b(fa|sp|su|wi)\s?-?\d{2}\b", RegexOptions.IgnoreCase | RegexOptions.Compiled);
    private static readonly Regex NotSemester = new(@"quarter|trimester|\bq[1-4]\b|\b(term|trimester)\s*[1-3]\b|\bwinter\b|\bwi\s?-?\d{2}\b", RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public const int MinTerms = 3;
    public const decimal MaxCredits = 6m;

    public static string? Infer(IEnumerable<string?> terms, IEnumerable<decimal?> credits, out string reason)
    {
        reason = "";
        var distinct = terms.Where(t => !string.IsNullOrWhiteSpace(t)).Select(t => t!.Trim().ToLowerInvariant()).Distinct().ToList();
        if (distinct.Count < MinTerms) return null;
        if (distinct.Any(t => NotSemester.IsMatch(t))) return null;

        var seasons = distinct.SelectMany(t => Season.Matches(t).Select(m => (m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value).ToLowerInvariant()[..2])).ToHashSet();
        if (!(seasons.Contains("fa") || seasons.Contains("au")) || !seasons.Contains("sp")) return null;
        if (credits.Any(c => c is > MaxCredits or <= 0)) return null;

        reason = $"The transcript does not say whether its credits are semester or quarter. Its {distinct.Count} terms are Fall and Spring" +
                 (seasons.Contains("su") ? " (with Summer)" : "") + " with no Winter term or quarter numbering, so semester credits are assumed (staff can correct this).";
        return "semester";
    }
}

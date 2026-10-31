using System.Text.RegularExpressions;

namespace TransferAgent.Core.Equivalency;

// A decision BU's Credit Evaluation already made: "Lakeshore MATH 151, 4 credits -> CAS MA 123". The credits are part of the key, because the same
// code with other credits is another course.
public sealed record OfficialEquivalency(
    int EquivalencyId,
    string InstitutionId,
    string CodeNormalised,
    decimal? Credits,
    string BuCourse,
    decimal? BuCredits,
    string Scope,                 // reusable | one-time
    string Status,                // active | revoked
    DateOnly? ValidFrom,
    DateOnly? ValidTo,
    string? ApprovedBy,
    DateTime? ApprovedAt);

// A hint from the sponsor's workbook (Northeastern and NYU only). Never applied automatically.
public sealed record SuggestedEquivalency(string InstitutionId, string Code, string BuCourse, string? MatchLevel, string? Notes);

public enum LookupKind
{
    Matched,    // an approved, active, in-date, reusable equivalency for exactly this course: applied automatically
    NearMiss,   // an approved equivalency exists for the same code but other credits: not applied, shown to the evaluator
    Hint,       // only workbook suggestions: the matcher and the evaluator start from them
    None,       // nothing known: the course is a Maybe and follows the syllabus path
}

public sealed record LookupResult(
    LookupKind Kind,
    OfficialEquivalency? Official,
    IReadOnlyList<SuggestedEquivalency> Suggestions,
    string Reason)
{
    public bool Applied => Kind == LookupKind.Matched;
}

public static partial class CourseCode
{
    // "math  151", "MATH151" and "Math-151" are one course; "210R" and "210 R" too. "CSCI-UA 202" -> "CSCI UA 202". Letters and digits are separated, everything else collapses to one space.
    public static string Normalise(string? code)
    {
        if (string.IsNullOrWhiteSpace(code)) return "";
        var spaced = DigitThenLetter().Replace(LetterThenDigit().Replace(code.ToUpperInvariant(), "$1 $2"), "$1 $2");
        return string.Join(' ', NotAlphanumeric().Replace(spaced, " ").Split(' ', StringSplitOptions.RemoveEmptyEntries));
    }

    [GeneratedRegex(@"([A-Z])(\d)")] private static partial Regex LetterThenDigit();
    [GeneratedRegex(@"(\d)([A-Z])")] private static partial Regex DigitThenLetter();
    [GeneratedRegex(@"[^A-Z0-9]+")] private static partial Regex NotAlphanumeric();
}

// Section 6.4 and 6.4b (step 2): exact decision reuse. Pure code, no AI. The caller passes the rows of the institution.
public static class EquivalencyLookup
{
    public static LookupResult Lookup(
        IReadOnlyList<OfficialEquivalency> official,
        IReadOnlyList<SuggestedEquivalency> suggested,
        string institutionId,
        string? code,
        decimal? credits,
        DateOnly today)
    {
        var normalised = CourseCode.Normalise(code);
        if (normalised.Length == 0)
            return new(LookupKind.None, null, [], "The course has no code, so no earlier decision can be looked up.");

        var sameCourse = official.Where(o => o.InstitutionId == institutionId && o.CodeNormalised == normalised).ToList();

        // Usable: approved and not revoked, reusable (a one-time decision belongs to one student), and inside its validity window.
        var usable = sameCourse.Where(o => o.Status == "active" && o.Scope == "reusable" && InWindow(o, today)).ToList();
        var exact = usable.Where(o => o.Credits == credits).OrderByDescending(o => o.ApprovedAt ?? DateTime.MinValue).ThenByDescending(o => o.EquivalencyId).FirstOrDefault();
        if (exact is not null)
            return new(LookupKind.Matched, exact, [], $"BU already approved {normalised} ({credits:0.##} credits) as {exact.BuCourse}; that decision is applied.");

        var hints = suggested.Where(s => s.InstitutionId == institutionId && CourseCode.Normalise(s.Code) == normalised).ToList();

        // The same code with different credits is not the same course: shown, never applied.
        var near = usable.OrderByDescending(o => o.ApprovedAt ?? DateTime.MinValue).FirstOrDefault();
        if (near is not null)
            return new(LookupKind.NearMiss, near, hints,
                $"BU approved {normalised} as {near.BuCourse} for {near.Credits:0.##} credits, but this transcript shows {credits:0.##}, so the decision is not applied automatically.");

        if (hints.Count > 0)
            return new(LookupKind.Hint, null, hints, $"No approved decision for {normalised}; the workbook suggests {string.Join(", ", hints.Select(h => h.BuCourse).Distinct())} as a starting point for the evaluator.");

        return new(LookupKind.None, null, [], $"Nothing is known about {normalised} at this school yet, so a syllabus is needed.");
    }

    private static bool InWindow(OfficialEquivalency o, DateOnly today) =>
        (o.ValidFrom is null || o.ValidFrom <= today) && (o.ValidTo is null || o.ValidTo >= today);
}

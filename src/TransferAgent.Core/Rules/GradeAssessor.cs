namespace TransferAgent.Core.Rules;

public enum GradeMeaning
{
    MeetsMinimum,    // a letter at or above the floor (C)
    BelowMinimum,    // C-, D, F, W, I, NR, or a result the institution records as failed
    InProgress,      // IP, PR, "in progress": no final grade yet
    NotGraded,       // nothing printed
    PassFail,        // P, S, CR: BU's policy for pass/fail grades is not known
    Transfer,        // T, TR: itself transferred in from another school
    Audit,           // AU: no credit
    Unmapped,        // a numeric or other scale that has not been mapped to the C-or-higher rule
}

public sealed record GradeAssessment(GradeMeaning Meaning, string Reason);

// The grade floor of the brief: C or higher transfers. Anything this does not know how to read goes to a person, never a guess.
public static class GradeAssessor
{
    private static readonly string[] Letters = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F"];
    private static readonly HashSet<string> PassFail = ["P", "PASS", "PASSED", "S", "SAT", "CR", "CREDIT", "NP", "U", "UNSAT"];
    private static readonly HashSet<string> TransferGrades = ["T", "TR", "TC", "TRF", "TRANSFER"];
    private static readonly HashSet<string> InProgress = ["IP", "PR", "IN PROGRESS", "CE", "CURRENTLY ENROLLED"];
    private static readonly HashSet<string> Failures = ["W", "WD", "WF", "WP", "I", "INC", "NR", "NC", "NG", "X"];

    public static GradeAssessment Assess(string? grade, string? result, decimal? creditsEarned, RulesConfig config)
    {
        // Where an institution prints a mark AND a result word, a recorded failure settles it; a "Pass" does not say whether the mark is a C.
        if (!string.IsNullOrWhiteSpace(result) && result.Trim().ToLowerInvariant() is "fail" or "failed" or "not passed" or "nicht bestanden")
            return new(GradeMeaning.BelowMinimum, $"The institution records this course as \"{result.Trim()}\".");

        // A repeated attempt that the school no longer counts, or a row it excludes from credit: the counted attempt is another row.
        if (!string.IsNullOrWhiteSpace(result) && result.Trim().ToLowerInvariant() is "repeated" or "excluded")
            return new(GradeMeaning.BelowMinimum, result.Trim().Equals("repeated", StringComparison.OrdinalIgnoreCase)
                ? "The school marks this attempt as repeated and no longer counted; the later attempt is evaluated instead."
                : "The school marks this course as excluded from credit.");

        var g = Normalise(grade);
        if (g.Length == 0)
            return creditsEarned == 0
                ? new(GradeMeaning.InProgress, "There is no grade yet and no credit earned, so the course looks unfinished.")
                : new(GradeMeaning.NotGraded, "No grade is printed for this course.");

        if (InProgress.Contains(g)) return new(GradeMeaning.InProgress, $"The grade is \"{grade!.Trim()}\" (in progress), so the course cannot be evaluated until the final grade is on a transcript.");
        if (g == "AU" || g == "AUDIT") return new(GradeMeaning.Audit, "Audited courses do not earn transfer credit.");
        if (TransferGrades.Contains(g)) return new(GradeMeaning.Transfer, "This course was itself transferred in from another school; the original school's transcript is needed.");
        if (PassFail.Contains(g)) return new(GradeMeaning.PassFail, $"The grade is \"{grade!.Trim()}\" (pass/fail); whether that earns credit needs a person to decide.");
        if (Failures.Contains(g))
            return new(GradeMeaning.BelowMinimum, g switch
            {
                "W" or "WD" or "WF" or "WP" => "The course was withdrawn from, so it earns no credit.",
                "I" or "INC" => "The course is marked incomplete, so it earns no credit yet.",
                _ => $"The grade \"{grade!.Trim()}\" earns no credit.",
            });

        var rank = Array.IndexOf(Letters, g);
        var floor = Array.IndexOf(Letters, config.MinimumGrade);
        if (rank >= 0 && floor >= 0)
            return rank <= floor
                ? new(GradeMeaning.MeetsMinimum, $"The grade {g} is {config.MinimumGrade} or higher.")
                : new(GradeMeaning.BelowMinimum, $"The grade {g} is below {config.MinimumGrade}; BU accepts {config.MinimumGrade} or higher.");

        return new(GradeMeaning.Unmapped, $"The grade \"{grade!.Trim()}\" is not on the US letter scale, and the rule for this grading scale has not been set, so a person will check it.");
    }

    private static string Normalise(string? grade) =>
        (grade ?? "").Trim().ToUpperInvariant().Replace('−', '-').Replace('–', '-').Replace(" ", " ");
}

using TransferAgent.Core.Equivalency;

namespace TransferAgent.Core.Tests;

public class CourseCodeTests
{
    [Theory]
    [InlineData("MATH 151", "MATH 151")]
    [InlineData("math  151", "MATH 151")]
    [InlineData("MATH151", "MATH 151")]
    [InlineData("Math-151", "MATH 151")]
    [InlineData("  math.151  ", "MATH 151")]
    [InlineData("CSCI-UA 202", "CSCI UA 202")]
    [InlineData("MATH-UA 233", "MATH UA 233")]
    [InlineData("CS 12", "CS 12")]
    [InlineData("CAS CS 112", "CAS CS 112")]
    [InlineData("CIS 210R", "CIS 210 R")]
    public void One_course_has_one_normal_form(string raw, string expected) => Assert.Equal(expected, CourseCode.Normalise(raw));

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("---")]
    public void No_code_is_empty(string? raw) => Assert.Equal("", CourseCode.Normalise(raw));

    [Fact]
    public void Different_courses_stay_different()
    {
        Assert.NotEqual(CourseCode.Normalise("MATH 151"), CourseCode.Normalise("MATH 1510"));
        Assert.NotEqual(CourseCode.Normalise("CS 12"), CourseCode.Normalise("CS 120"));
    }
}

public class EquivalencyLookupTests
{
    private static readonly DateOnly Today = new(2026, 10, 29);
    private const string Lakeshore = "I-lake";
    private const string Neu = "NEU";

    private static OfficialEquivalency Official(string code = "MATH 151", decimal? credits = 4m, string bu = "CAS MA 123", string scope = "reusable", string status = "active",
        DateOnly? from = null, DateOnly? to = null, string inst = Lakeshore, int id = 1, DateTime? approved = null) =>
        new(id, inst, code, credits, bu, 4m, scope, status, from, to, "Credit Evaluation", approved ?? new DateTime(2025, 9, 1));

    private static LookupResult Look(IReadOnlyList<OfficialEquivalency> o, string code = "MATH 151", decimal? credits = 4m, string inst = Lakeshore, IReadOnlyList<SuggestedEquivalency>? s = null) =>
        EquivalencyLookup.Lookup(o, s ?? [], inst, code, credits, Today);

    // ---- an exact, approved decision is applied ----

    [Fact]
    public void An_approved_decision_for_exactly_this_course_is_applied()
    {
        var r = Look([Official()]);
        Assert.Equal(LookupKind.Matched, r.Kind);
        Assert.True(r.Applied);
        Assert.Equal("CAS MA 123", r.Official!.BuCourse);
        Assert.Contains("MATH 151", r.Reason);
        Assert.Contains("CAS MA 123", r.Reason);
    }

    [Theory]
    [InlineData("math 151")]
    [InlineData("MATH151")]
    [InlineData("Math-151")]
    public void The_code_is_matched_however_it_is_written(string printed) => Assert.Equal(LookupKind.Matched, Look([Official()], printed).Kind);

    [Fact]
    public void Credits_of_4_and_4_00_are_the_same() => Assert.Equal(LookupKind.Matched, Look([Official(credits: 4.00m)], credits: 4m).Kind);

    [Fact]
    public void Another_school_never_matches() => Assert.Equal(LookupKind.None, Look([Official()], inst: "I-other").Kind);

    // ---- what is NOT applied ----

    [Fact]
    public void The_same_code_with_other_credits_is_a_near_miss_and_is_never_applied()
    {
        var r = Look([Official(credits: 4m)], credits: 3m);
        Assert.Equal(LookupKind.NearMiss, r.Kind);
        Assert.False(r.Applied);
        Assert.Equal("CAS MA 123", r.Official!.BuCourse);
        Assert.Contains("not applied automatically", r.Reason);
    }

    [Fact]
    public void A_revoked_decision_is_not_used()
    {
        var r = Look([Official(status: "revoked")]);
        Assert.Equal(LookupKind.None, r.Kind);
    }

    [Fact]
    public void A_one_time_decision_belongs_to_one_student_and_is_not_reused() => Assert.Equal(LookupKind.None, Look([Official(scope: "one-time")]).Kind);

    [Fact]
    public void A_decision_outside_its_validity_window_is_not_used()
    {
        Assert.Equal(LookupKind.None, Look([Official(to: new DateOnly(2026, 6, 30))]).Kind);      // expired
        Assert.Equal(LookupKind.None, Look([Official(from: new DateOnly(2027, 1, 1))]).Kind);     // not yet valid
    }

    [Fact]
    public void The_window_is_inclusive_on_both_ends()
    {
        Assert.Equal(LookupKind.Matched, Look([Official(to: Today)]).Kind);
        Assert.Equal(LookupKind.Matched, Look([Official(from: Today)]).Kind);
    }

    [Fact]
    public void A_course_with_no_code_cannot_be_looked_up()
    {
        var r = Look([Official()], code: "");
        Assert.Equal(LookupKind.None, r.Kind);
        Assert.Contains("no code", r.Reason);
    }

    // ---- workbook hints ----

    private static SuggestedEquivalency Hint(string code = "CS 4400", string bu = "CAS CS 320", string level = "Must be taken at BU", string inst = Neu) => new(inst, code, bu, level, "Group C");

    [Fact]
    public void A_workbook_suggestion_is_only_a_hint()
    {
        var r = Look([], "CS 2510", 4m, Neu, [Hint("CS 2510", "CAS CS 112", "Likely equivalent")]);
        Assert.Equal(LookupKind.Hint, r.Kind);
        Assert.False(r.Applied);
        Assert.Equal("CAS CS 112", Assert.Single(r.Suggestions).BuCourse);
        Assert.Contains("starting point", r.Reason);
    }

    [Fact]
    public void Hints_are_matched_on_the_normalised_code_and_the_school()
    {
        Assert.Equal(LookupKind.Hint, Look([], "cs4400", 4m, Neu, [Hint("CS 4400")]).Kind);
        Assert.Equal(LookupKind.None, Look([], "CS 4400", 4m, "NYU", [Hint("CS 4400")]).Kind);
        Assert.Equal(LookupKind.Hint, Look([], "CSCI UA 202", 4m, "NYU", [Hint("CSCI-UA 202", inst: "NYU", bu: "CAS CS 350")]).Kind);
    }

    [Fact]
    public void An_official_decision_beats_a_hint()
    {
        var r = Look([Official("CS 2510", 4m, "CAS CS 112", inst: Neu)], "CS 2510", 4m, Neu, [Hint("CS 2510", "CAS CS 111", "Partial - syllabus review")]);
        Assert.Equal(LookupKind.Matched, r.Kind);
        Assert.Equal("CAS CS 112", r.Official!.BuCourse);
    }

    [Fact]
    public void A_near_miss_still_carries_the_hints_for_the_evaluator()
    {
        var r = Look([Official("CS 2510", 4m, "CAS CS 112", inst: Neu)], "CS 2510", 5m, Neu, [Hint("CS 2510", "CAS CS 112", "Likely equivalent")]);
        Assert.Equal(LookupKind.NearMiss, r.Kind);
        Assert.Single(r.Suggestions);
    }

    [Fact]
    public void Nothing_known_means_a_syllabus_is_needed()
    {
        var r = Look([], "CIS 210");
        Assert.Equal(LookupKind.None, r.Kind);
        Assert.Contains("syllabus is needed", r.Reason);
    }

    // ---- several decisions ----

    [Fact]
    public void The_most_recent_of_several_matching_decisions_wins()
    {
        var older = Official(bu: "CAS MA 123", id: 1, approved: new DateTime(2024, 1, 1));
        var newer = Official(bu: "CAS MA 124", id: 2, approved: new DateTime(2025, 9, 1));
        Assert.Equal("CAS MA 124", Look([older, newer]).Official!.BuCourse);
        Assert.Equal("CAS MA 124", Look([newer, older]).Official!.BuCourse);
    }

    [Fact]
    public void A_usable_decision_wins_over_a_revoked_one()
    {
        var revoked = Official(bu: "CAS MA 999", id: 1, status: "revoked", approved: new DateTime(2026, 1, 1));
        var active = Official(bu: "CAS MA 123", id: 2, approved: new DateTime(2025, 1, 1));
        Assert.Equal("CAS MA 123", Look([revoked, active]).Official!.BuCourse);
    }

    [Fact]
    public void The_same_input_always_gives_the_same_answer()
    {
        var rows = new[] { Official(), Official("PSYC 101", 4m, "CAS PS 101", id: 2) };
        Assert.Equal(Look(rows).Reason, Look(rows).Reason);
        Assert.Equal(Look(rows, "PSYC 101").Official!.BuCourse, Look(rows, "PSYC 101").Official!.BuCourse);
    }
}

using TransferAgent.Core.Rules;

namespace TransferAgent.Core.Tests;

public class ProgramRulesTests
{
    private static RulesConfig Cfg => RulesConfig.Default;

    // BU catalog rows as the workbook loader stores them.
    private static BuCourse Bu(string code, string program, string type, decimal credits = 4m) => new(code, program, type, credits);

    private static readonly BuCourse Cs111 = Bu("CAS CS 111", "Computer Science", "Core (Group A)");
    private static readonly BuCourse Cs112 = Bu("CAS CS 112", "Computer Science", "Core (Group A)");
    private static readonly BuCourse Cs320 = Bu("CAS CS 320", "Computer Science", "Group C (BU only)");
    private static readonly BuCourse Cs332 = Bu("CAS CS 332", "Computer Science", "Group C (BU only)");
    private static readonly BuCourse Cs350 = Bu("CAS CS 350", "Computer Science", "Group C (BU only)");

    private static MappedCourse Map(string transfer, BuCourse bu, decimal? awarded = 4m, bool? after = null) => new(transfer, bu, awarded, after);

    private static ProgramRuleResult Eval(string program, params MappedCourse[] mappings) => ProgramRules.Evaluate(program, mappings, Cfg);

    // ---------- Group C: BU only ----------

    [Theory]
    [InlineData("CAS CS 320")]
    [InlineData("CAS CS 332")]
    [InlineData("CAS CS 350")]
    public void The_three_group_c_courses_cannot_be_the_target_of_a_transfer(string code)
    {
        var bu = code switch { "CAS CS 320" => Cs320, "CAS CS 332" => Cs332, _ => Cs350 };
        var r = Eval("Computer Science", Map("NEU CS 4400", bu));
        Assert.True(r.Blocks("NEU CS 4400", code));
        var flag = Assert.Single(r.Flags, f => f.Kind == ProgramFlagKind.BuOnlyCourse);
        Assert.Equal(ProgramSeverity.Block, flag.Severity);
        Assert.Contains("must be taken at BU", flag.Message);
        Assert.Contains("elective", flag.Message);
    }

    [Fact]
    public void An_ordinary_course_is_not_blocked() => Assert.False(Eval("Computer Science", Map("NEU CS 2510", Cs112)).Blocks("NEU CS 2510", "CAS CS 112"));

    [Fact]
    public void The_block_is_read_from_the_catalog_so_a_new_bu_only_course_needs_no_code_change()
    {
        var future = Bu("CAS CS 999", "Computer Science", "Group D (bu only)");
        Assert.True(Eval("Computer Science", Map("X 1", future)).Blocks("X 1", "CAS CS 999"));
    }

    [Fact]
    public void Only_the_blocked_mapping_is_blocked_in_a_case_with_several()
    {
        var r = Eval("Computer Science", Map("A", Cs111), Map("B", Cs320), Map("C", Cs112));
        Assert.False(r.Blocks("A", "CAS CS 111"));
        Assert.True(r.Blocks("B", "CAS CS 320"));
        Assert.False(r.Blocks("C", "CAS CS 112"));
    }

    [Fact]
    public void The_marker_text_comes_from_the_settings()
    {
        var cfg = Cfg with { Programs = Cfg.Programs with { BuOnlyMarker = "residency required" } };
        Assert.False(ProgramRules.Evaluate("Computer Science", [Map("X", Cs320)], cfg).Blocks("X", "CAS CS 320"));
    }

    // ---------- Economics: at most four courses at 200 level or above ----------

    private static BuCourse Ec(int n) => Bu($"CAS EC {n}", "Economics", n < 200 ? "Intro" : "Core");

    [Fact]
    public void Level_comes_from_the_three_digit_number_in_the_code()
    {
        Assert.Equal(201, ProgramRules.Level("CAS EC 201"));
        Assert.Equal(101, ProgramRules.Level("CAS EC 101"));
        Assert.Equal(0, ProgramRules.Level("CAS EC"));
    }

    [Fact]
    public void Four_upper_level_courses_reach_the_limit_without_a_warning()
    {
        var r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)));
        Assert.Contains(r.Flags, f => f.Kind == ProgramFlagKind.CapReached && f.TransferCode == "D" && f.Severity == ProgramSeverity.Info);
        Assert.DoesNotContain(r.Flags, f => f.Kind == ProgramFlagKind.CapExceeded);
        Assert.False(r.NeedsEvaluator);
    }

    [Fact]
    public void The_fifth_upper_level_course_is_warned_about_and_only_the_fifth()
    {
        var r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301)));
        var flag = Assert.Single(r.Flags, f => f.Kind == ProgramFlagKind.CapExceeded);
        Assert.Equal("E", flag.TransferCode);
        Assert.Equal(ProgramSeverity.Warn, flag.Severity);
        Assert.Contains("at most 4", flag.Message);
        Assert.Contains("number 5", flag.Message);
        Assert.True(r.NeedsEvaluator);
    }

    [Fact]
    public void Introductory_courses_do_not_count_toward_the_cap()
    {
        var r = Eval("Economics", Map("I1", Ec(101)), Map("I2", Ec(102)), Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)));
        Assert.DoesNotContain(r.Flags, f => f.Kind == ProgramFlagKind.CapExceeded);
        Assert.Equal("D", Assert.Single(r.Flags, f => f.Kind == ProgramFlagKind.CapReached).TransferCode);
    }

    [Fact]
    public void Courses_taken_before_matriculation_are_not_counted_and_unknown_timing_is_counted()
    {
        var r = Eval("Economics", Map("A", Ec(201), after: false), Map("B", Ec(202), after: false), Map("C", Ec(203)), Map("D", Ec(204), after: true),
            Map("E", Ec(301)), Map("F", Ec(302)), Map("G", Ec(303)));
        // counted: C, D, E, F (four, limit reached), G is the fifth
        Assert.Equal("G", Assert.Single(r.Flags, f => f.Kind == ProgramFlagKind.CapExceeded).TransferCode);
    }

    [Fact]
    public void The_cap_applies_to_economics_students_only()
    {
        var r = Eval("Computer Science", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301)));
        Assert.DoesNotContain(r.Flags, f => f.Kind is ProgramFlagKind.CapExceeded or ProgramFlagKind.CapReached);
    }

    [Fact]
    public void A_non_economics_course_never_counts_for_an_economics_student()
    {
        var r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("M", Bu("CAS MA 225", "Mathematics", "Lower division")));
        Assert.DoesNotContain(r.Flags, f => f.Kind == ProgramFlagKind.CapExceeded);
    }

    [Fact]
    public void The_limit_and_level_come_from_the_settings()
    {
        var cfg = Cfg with { Programs = Cfg.Programs with { EconomicsUpperTransferMax = 2, EconomicsUpperLevelFrom = 100 } };
        var r = ProgramRules.Evaluate("Economics", [Map("A", Ec(101)), Map("B", Ec(102)), Map("C", Ec(201))], cfg);
        Assert.Equal("C", Assert.Single(r.Flags, f => f.Kind == ProgramFlagKind.CapExceeded).TransferCode);
    }

    // ---------- Biology: at least five BI courses beyond BI 107/108 at BU ----------

    private static BuCourse Bi(int n) => Bu($"CAS BI {n}", "Biology", n < 200 ? "Intro" : "Core");

    [Fact]
    public void The_intro_pair_never_raises_a_residency_flag()
    {
        var r = Eval("Biology", Map("A", Bi(107)), Map("B", Bi(108)));
        Assert.DoesNotContain(r.Flags, f => f.Kind is ProgramFlagKind.ResidencyCheck or ProgramFlagKind.ResidencyBreach);
    }

    [Fact]
    public void Courses_beyond_the_intro_pair_ask_an_evaluator_to_check_residency()
    {
        var r = Eval("Biology", Map("A", Bi(203)), Map("B", Bi(206)));
        Assert.Equal(2, r.Flags.Count(f => f.Kind == ProgramFlagKind.ResidencyCheck));
        var flag = r.Flags.First(f => f.Kind == ProgramFlagKind.ResidencyCheck);
        Assert.Equal(ProgramSeverity.Warn, flag.Severity);
        Assert.Contains("2 Biology course(s)", flag.Message);
        Assert.Contains("At least 5", flag.Message);
        Assert.True(r.NeedsEvaluator);
    }

    [Fact]
    public void Chemistry_and_other_departments_are_not_biology_courses() =>
        Assert.DoesNotContain(Eval("Biology", Map("A", Bu("CAS CH 203", "Biology", "Supporting (Chemistry)"))).Flags, f => f.Kind == ProgramFlagKind.ResidencyCheck);

    [Fact]
    public void Once_the_degree_size_is_known_a_real_breach_is_reported()
    {
        // 7 courses beyond the intro pair, 5 must be taken at BU: at most 2 may be transferred
        var cfg = Cfg with { Programs = Cfg.Programs with { BiologyBeyondIntroTotal = 7 } };
        var two = ProgramRules.Evaluate("Biology", [Map("A", Bi(203)), Map("B", Bi(206))], cfg);
        Assert.DoesNotContain(two.Flags, f => f.Kind == ProgramFlagKind.ResidencyBreach);

        var three = ProgramRules.Evaluate("Biology", [Map("A", Bi(203)), Map("B", Bi(206)), Map("C", Bi(301))], cfg);
        Assert.Equal(3, three.Flags.Count(f => f.Kind == ProgramFlagKind.ResidencyBreach));
        Assert.Contains("would breach the residency rule", three.Flags.First(f => f.Kind == ProgramFlagKind.ResidencyBreach).Message);
    }

    [Fact]
    public void Residency_applies_to_biology_students_only() =>
        Assert.Empty(Eval("Computer Science", Map("A", Bi(203))).Flags.Where(f => f.Kind is ProgramFlagKind.ResidencyCheck or ProgramFlagKind.ResidencyBreach));

    [Fact]
    public void The_intro_courses_and_the_minimum_come_from_the_settings()
    {
        var cfg = Cfg with { Programs = Cfg.Programs with { BiologyIntroCourses = ["BI 107", "BI 108", "BI 203"], BiologyBeyondIntroMinAtBu = 3 } };
        var r = ProgramRules.Evaluate("Biology", [Map("A", Bi(203)), Map("B", Bi(206))], cfg);
        var flag = Assert.Single(r.Flags, f => f.Kind == ProgramFlagKind.ResidencyCheck);
        Assert.Equal("B", flag.TransferCode);
        Assert.Contains("At least 3", flag.Message);
    }

    // ---------- credit mismatch ----------

    [Fact]
    public void A_converted_quarter_course_against_a_four_credit_bu_course_shows_both_numbers_and_does_not_reject()
    {
        var r = Eval("Computer Science", Map("Harbor CS 12", Cs111, awarded: 2.66m));
        var flag = Assert.Single(r.Flags);
        Assert.Equal(ProgramFlagKind.CreditMismatch, flag.Kind);
        Assert.Equal(ProgramSeverity.Warn, flag.Severity);
        Assert.Contains("2.66", flag.Message);
        Assert.Contains("4", flag.Message);
        Assert.Contains("not rejected automatically", flag.Message);
        Assert.False(r.Blocks("Harbor CS 12", "CAS CS 111"));
    }

    [Fact]
    public void A_five_credit_course_against_a_four_credit_bu_course_is_flagged_too() =>
        Assert.Contains(Eval("Computer Science", Map("NEU CS 2510", Cs112, awarded: 5m)).Flags, f => f.Kind == ProgramFlagKind.CreditMismatch && f.Message.Contains("5"));

    [Fact]
    public void Equal_credits_are_not_a_mismatch() =>
        Assert.Empty(Eval("Computer Science", Map("X", Cs112, awarded: 4m)).Flags);

    [Fact]
    public void Missing_numbers_are_not_compared()
    {
        Assert.Empty(Eval("Computer Science", Map("X", Cs112, awarded: null)).Flags);
        Assert.Empty(Eval("Computer Science", Map("X", new BuCourse("CAS CS 112", "Computer Science", "Core", null), awarded: 4m)).Flags);
    }

    // ---------- the whole case at once ----------

    [Fact]
    public void One_mapping_can_carry_several_flags_and_each_is_reported()
    {
        // an Economics student maps a 3-credit course to a fifth upper-level course
        var r = Eval("Economics", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301), awarded: 3m));
        var kinds = r.For("E", "CAS EC 301").Select(f => f.Kind).ToList();
        Assert.Contains(ProgramFlagKind.CapExceeded, kinds);
        Assert.Contains(ProgramFlagKind.CreditMismatch, kinds);
    }

    [Fact]
    public void A_clean_case_has_no_flags_and_needs_no_evaluator() =>
        Assert.Empty(Eval("Computer Science", Map("A", Cs111), Map("B", Cs112)).Flags);

    [Fact]
    public void An_empty_case_is_fine() => Assert.Empty(Eval("Economics").Flags);

    [Fact]
    public void The_same_input_always_gives_the_same_flags()
    {
        MappedCourse[] input = [Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301), awarded: 3m), Map("F", Cs320)];
        Assert.Equal(Eval("Economics", input).Flags.Select(f => f.Message), Eval("Economics", input).Flags.Select(f => f.Message));
    }

    [Fact]
    public void Program_names_are_case_and_space_insensitive() =>
        Assert.Contains(Eval("  economics ", Map("A", Ec(201)), Map("B", Ec(202)), Map("C", Ec(203)), Map("D", Ec(204)), Map("E", Ec(301))).Flags, f => f.Kind == ProgramFlagKind.CapExceeded);
}

public class ProgramSettingsTests
{
    private static RulesConfig From(params (string Key, string Value, bool Confirmed)[] rows) => RulesConfig.FromSettings(rows);

    [Fact]
    public void No_rows_gives_the_workbook_defaults()
    {
        var p = From().Programs;
        Assert.Equal("BU only", p.BuOnlyMarker);
        Assert.Equal(200, p.EconomicsUpperLevelFrom);
        Assert.Equal(4, p.EconomicsUpperTransferMax);
        Assert.Equal(["BI 107", "BI 108"], p.BiologyIntroCourses);
        Assert.Equal(5, p.BiologyBeyondIntroMinAtBu);
        Assert.Null(p.BiologyBeyondIntroTotal);
    }

    [Fact]
    public void Rows_override_the_defaults()
    {
        var p = From(("program.economics.upper_transfer_max", "3", true), ("program.economics.upper_level_from", "300", true),
            ("program.biology.intro_courses", "BI 107, BI 108, BI 109", true), ("program.biology.beyond_intro_min_at_bu", "6", true),
            ("program.biology.beyond_intro_total", "9", true), ("program.group_c.marker", "No transfer", true)).Programs;
        Assert.Equal(3, p.EconomicsUpperTransferMax);
        Assert.Equal(300, p.EconomicsUpperLevelFrom);
        Assert.Equal(["BI 107", "BI 108", "BI 109"], p.BiologyIntroCourses);
        Assert.Equal(6, p.BiologyBeyondIntroMinAtBu);
        Assert.Equal(9, p.BiologyBeyondIntroTotal);
        Assert.Equal("No transfer", p.BuOnlyMarker);
    }

    [Theory]
    [InlineData("program.economics.upper_transfer_max", "many")]
    [InlineData("program.economics.upper_transfer_max", "0")]
    [InlineData("program.biology.beyond_intro_total", "-1")]
    [InlineData("program.biology.beyond_intro_min_at_bu", "x")]
    public void An_unreadable_value_keeps_the_default(string key, string value)
    {
        var p = From((key, value, true)).Programs;
        Assert.Equal(4, p.EconomicsUpperTransferMax);
        Assert.Null(p.BiologyBeyondIntroTotal);
        Assert.Equal(5, p.BiologyBeyondIntroMinAtBu);
    }
}

using TransferAgent.Core.Rules;

namespace TransferAgent.Core.Tests;

public class CreditConverterTests
{
    private static RulesConfig Cfg => RulesConfig.Default;

    // ---- the brief: a quarter credit is two-thirds of a semester credit, truncated to two decimals ----

    [Fact]
    public void The_brief_example_four_quarter_credits_are_2_66()
    {
        var r = CreditConverter.Convert(4m, "quarter", Cfg);
        Assert.Equal(2.66m, r.BuCredits);
        Assert.False(r.NeedsReview);
        Assert.Contains("2.66", r.Reason);
        Assert.Contains("two-thirds of a semester credit", r.Reason);
    }

    [Theory]
    [InlineData(1, 0.66)]
    [InlineData(2, 1.33)]
    [InlineData(3, 2.00)]
    [InlineData(4, 2.66)]
    [InlineData(5, 3.33)]
    [InlineData(6, 4.00)]
    [InlineData(7, 4.66)]
    [InlineData(8, 5.33)]
    [InlineData(9, 6.00)]
    [InlineData(12, 8.00)]
    public void Quarter_credits_are_truncated_never_rounded_up(int quarter, double expected) =>
        Assert.Equal((decimal)expected, CreditConverter.Convert(quarter, "quarter", Cfg).BuCredits);

    [Theory]
    [InlineData(1.5, 1.00)]
    [InlineData(4.5, 3.00)]
    [InlineData(0.5, 0.33)]
    public void Fractional_quarter_credits_use_the_same_rule(double quarter, double expected) =>
        Assert.Equal((decimal)expected, CreditConverter.Convert((decimal)quarter, "quarter", Cfg).BuCredits);

    [Fact]
    public void Rounding_can_be_switched_on_in_the_settings_and_then_gives_2_67()
    {
        var round = Cfg with { Rounding = CreditRounding.Round };
        Assert.Equal(2.67m, CreditConverter.Convert(4m, "quarter", round).BuCredits);
        Assert.Equal(2.66m, CreditConverter.Convert(4m, "quarter", Cfg).BuCredits);
    }

    [Fact]
    public void Semester_credits_count_one_for_one()
    {
        var r = CreditConverter.Convert(4m, "semester", Cfg);
        Assert.Equal(4m, r.BuCredits);
        Assert.False(r.NeedsReview);
        Assert.Contains("one for one", r.Reason);
    }

    [Fact]
    public void The_calendar_name_is_case_and_space_insensitive() =>
        Assert.Equal(2.66m, CreditConverter.Convert(4m, "  Quarter ", Cfg).BuCredits);

    [Fact]
    public void An_unconfirmed_ratio_converts_but_always_goes_to_a_person()
    {
        var r = CreditConverter.Convert(3m, "trimester", Cfg);
        Assert.Equal(2.00m, r.BuCredits);
        Assert.True(r.NeedsReview);
        Assert.Contains("not been confirmed with BU", r.Reason);
    }

    [Theory]
    [InlineData("unknown")]
    [InlineData("other")]
    [InlineData("")]
    [InlineData("year-long")]
    public void An_unknown_calendar_is_never_converted_on_a_guess(string calendar)
    {
        var r = CreditConverter.Convert(4m, calendar, Cfg);
        Assert.Null(r.BuCredits);
        Assert.True(r.NeedsReview);
    }

    [Theory]
    [InlineData(null)]
    [InlineData(0)]
    [InlineData(-3)]
    public void No_usable_credit_value_goes_to_a_person(int? credits)
    {
        var r = CreditConverter.Convert(credits, "semester", Cfg);
        Assert.Null(r.BuCredits);
        Assert.True(r.NeedsReview);
    }

    [Fact]
    public void The_original_helper_still_gives_the_same_answer() =>
        Assert.Equal(2.66m, CreditConversion.QuarterToSemester(4m));
}

public class GradeAssessorTests
{
    private static GradeAssessment A(string? grade, string? result = null, decimal? earned = null, RulesConfig? cfg = null) =>
        GradeAssessor.Assess(grade, result, earned, cfg ?? RulesConfig.Default);

    [Theory]
    [InlineData("A+")] [InlineData("A")] [InlineData("A-")] [InlineData("B+")] [InlineData("B")] [InlineData("B-")] [InlineData("C+")] [InlineData("C")]
    public void C_or_higher_meets_the_floor(string grade) => Assert.Equal(GradeMeaning.MeetsMinimum, A(grade).Meaning);

    [Theory]
    [InlineData("C-")] [InlineData("D+")] [InlineData("D")] [InlineData("D-")] [InlineData("F")]
    public void Below_C_does_not(string grade)
    {
        var r = A(grade);
        Assert.Equal(GradeMeaning.BelowMinimum, r.Meaning);
        Assert.Contains("below C", r.Reason);
    }

    [Theory]
    [InlineData("W", "withdrawn")]
    [InlineData("WF", "withdrawn")]
    [InlineData("I", "incomplete")]
    [InlineData("NR", "earns no credit")]
    [InlineData("NC", "earns no credit")]
    public void Withdrawals_incompletes_and_non_reports_earn_nothing(string grade, string phrase)
    {
        var r = A(grade);
        Assert.Equal(GradeMeaning.BelowMinimum, r.Meaning);
        Assert.Contains(phrase, r.Reason);
    }

    [Theory]
    [InlineData("b+")]
    [InlineData("  B+ ")]
    [InlineData("A−")]      // a Unicode minus sign
    public void Case_spacing_and_the_unicode_minus_are_understood(string grade) => Assert.Equal(GradeMeaning.MeetsMinimum, A(grade).Meaning);

    [Fact]
    public void A_unicode_minus_C_is_still_below_the_floor() => Assert.Equal(GradeMeaning.BelowMinimum, A("C−").Meaning);

    [Theory]
    [InlineData("P")] [InlineData("Pass")] [InlineData("S")] [InlineData("CR")] [InlineData("NP")]
    public void Pass_fail_grades_go_to_a_person_because_the_policy_is_not_known(string grade) => Assert.Equal(GradeMeaning.PassFail, A(grade).Meaning);

    [Theory]
    [InlineData("T")] [InlineData("TR")] [InlineData("tc")]
    public void A_transferred_in_course_needs_the_original_transcript(string grade) => Assert.Equal(GradeMeaning.Transfer, A(grade).Meaning);

    [Theory]
    [InlineData("IP")] [InlineData("PR")] [InlineData("In Progress")] [InlineData("CE")]
    public void An_unfinished_course_waits_for_its_final_grade(string grade) => Assert.Equal(GradeMeaning.InProgress, A(grade).Meaning);

    [Fact]
    public void An_audited_course_earns_no_credit() => Assert.Equal(GradeMeaning.Audit, A("AU").Meaning);

    [Fact]
    public void No_grade_with_zero_earned_credits_looks_unfinished() => Assert.Equal(GradeMeaning.InProgress, A(null, null, 0m).Meaning);

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    public void No_grade_at_all_is_not_graded(string? grade) => Assert.Equal(GradeMeaning.NotGraded, A(grade).Meaning);

    [Theory]
    [InlineData("72")]
    [InlineData("85.5")]
    [InlineData("1,7")]
    [InlineData("Distinction")]
    [InlineData("2:1")]
    public void Other_scales_are_never_guessed_they_go_to_a_person(string grade)
    {
        var r = A(grade);
        Assert.Equal(GradeMeaning.Unmapped, r.Meaning);
        Assert.Contains("has not been set", r.Reason);
    }

    [Theory]
    [InlineData("Fail")]
    [InlineData("failed")]
    [InlineData("Not passed")]
    public void A_recorded_failure_settles_it_whatever_the_mark(string result) => Assert.Equal(GradeMeaning.BelowMinimum, A("38", result).Meaning);

    [Fact]
    public void A_pass_word_does_not_say_the_mark_is_a_C() => Assert.Equal(GradeMeaning.Unmapped, A("72", "Pass").Meaning);

    [Fact]
    public void The_floor_comes_from_the_settings()
    {
        var b = RulesConfig.Default with { MinimumGrade = "B" };
        Assert.Equal(GradeMeaning.BelowMinimum, A("B-", cfg: b).Meaning);
        Assert.Equal(GradeMeaning.MeetsMinimum, A("B", cfg: b).Meaning);
    }
}

public class DeadlinePolicyTests
{
    private static RulesConfig Cfg => RulesConfig.Default;

    [Theory]
    [InlineData("Fall 2026", 2026, 9, 1)]
    [InlineData("fall semester 2026", 2026, 9, 1)]
    [InlineData("2026 Fall", 2026, 9, 1)]
    [InlineData("Spring 2027", 2027, 1, 15)]
    [InlineData("Summer 2026", 2026, 5, 15)]
    [InlineData("Winter 2027", 2027, 1, 1)]
    public void Start_terms_are_understood_in_either_order(string term, int y, int m, int d) =>
        Assert.Equal(new DateOnly(y, m, d), DeadlinePolicy.TermStartDate(term, Cfg, out _));

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("September 2026")]
    [InlineData("TBD")]
    [InlineData("Fall")]
    [InlineData("Fall 1066")]
    public void Anything_else_gives_no_deadline_rather_than_an_invented_one(string? term) =>
        Assert.Null(DeadlinePolicy.Status(term, new DateOnly(2026, 10, 29), Cfg));

    [Fact]
    public void The_deadline_is_one_year_after_the_start_term()
    {
        var s = DeadlinePolicy.Status("Fall 2026", new DateOnly(2026, 10, 29), Cfg)!;
        Assert.Equal(new DateOnly(2027, 9, 1), s.Deadline);
        Assert.Equal(new DateOnly(2027, 9, 1).DayNumber - new DateOnly(2026, 10, 29).DayNumber, s.DaysRemaining);
        Assert.False(s.Passed);
    }

    [Fact]
    public void The_deadline_day_itself_is_still_open_and_the_next_day_is_not()
    {
        Assert.False(DeadlinePolicy.Status("Fall 2026", new DateOnly(2027, 9, 1), Cfg)!.Passed);
        Assert.True(DeadlinePolicy.Status("Fall 2026", new DateOnly(2027, 9, 2), Cfg)!.Passed);
        Assert.Equal(0, DeadlinePolicy.Status("Fall 2026", new DateOnly(2027, 9, 1), Cfg)!.DaysRemaining);
        Assert.Equal(-1, DeadlinePolicy.Status("Fall 2026", new DateOnly(2027, 9, 2), Cfg)!.DaysRemaining);
    }

    [Fact]
    public void Reminders_fall_60_30_and_7_days_before_the_deadline_earliest_first()
    {
        var s = DeadlinePolicy.Status("Fall 2026", new DateOnly(2026, 10, 29), Cfg)!;
        Assert.Equal([new DateOnly(2027, 7, 3), new DateOnly(2027, 8, 2), new DateOnly(2027, 8, 25)], s.ReminderDates);
    }

    [Fact]
    public void A_deadline_from_an_unconfirmed_start_date_says_so()
    {
        Assert.True(DeadlinePolicy.Status("Fall 2026", new DateOnly(2026, 10, 29), Cfg)!.Approximate);
        var confirmed = Cfg with { TermStarts = new Dictionary<string, TermStart> { ["fall"] = new(9, 2, true) } };
        Assert.False(DeadlinePolicy.Status("Fall 2026", new DateOnly(2026, 10, 29), confirmed)!.Approximate);
    }

    [Fact]
    public void The_length_of_the_window_comes_from_the_settings()
    {
        var eighteen = Cfg with { DeadlineMonths = 18 };
        Assert.Equal(new DateOnly(2028, 3, 1), DeadlinePolicy.Status("Fall 2026", new DateOnly(2026, 10, 29), eighteen)!.Deadline);
    }
}

public class RulesEngineTests
{
    private static readonly DateOnly Today = new(2026, 10, 29);
    private static RulesConfig Cfg => RulesConfig.Default;
    private static readonly StudentInput Jordan = new("Fall 2026");

    private static CourseInput Course(string grade = "B+", decimal credits = 4m, string calendar = "semester", string? result = null, decimal? earned = null, CourseKind kind = CourseKind.Regular) =>
        new("MATH 151", "Calculus I", credits, earned ?? credits, grade, result, calendar, kind);

    private static CourseRuleResult Run(CourseInput c, StudentInput? s = null, DateOnly? today = null) =>
        RulesEngine.Evaluate(c, s ?? Jordan, today ?? Today, Cfg);

    // ---- where the credit was earned, and repeated attempts ----

    [Theory]
    [InlineData(CourseKind.TransferredIn, "transfer credit")]
    [InlineData(CourseKind.ExamCredit, "credit by examination")]
    public void Transfer_and_exam_credit_go_to_a_person_even_with_a_good_grade(CourseKind kind, string said)
    {
        var r = Run(Course("A", kind: kind));
        Assert.Equal(Eligibility.NeedsReview, r.Eligibility);
        Assert.Contains(r.Reasons, x => x.Contains(said));
    }

    [Fact]
    public void A_repeated_attempt_no_longer_counted_earns_nothing_even_with_a_good_grade()
    {
        var r = Run(Course("B", result: "Repeated"));
        Assert.Equal(Eligibility.NotEligible, r.Eligibility);
        Assert.Contains(r.Reasons, x => x.Contains("later attempt"));
    }

    [Fact]
    public void An_unfinished_thesis_with_PR_or_no_grade_waits_for_the_final_grade()
    {
        Assert.Equal(Eligibility.PendingFinalGrade, Run(Course("PR", 3m, earned: 0m)).Eligibility);
        Assert.Equal(Eligibility.PendingFinalGrade, Run(new CourseInput("COMP 7430", "Master's Thesis - Comp Sci", 3m, 0m, null, null, "semester")).Eligibility);
    }

    // ---- the Case A demo courses ----

    [Fact]
    public void A_semester_course_with_a_good_grade_is_eligible_at_its_own_credits()
    {
        var r = Run(Course("A-"));
        Assert.Equal(Eligibility.Eligible, r.Eligibility);
        Assert.Equal(4m, r.BuCredits);
        Assert.False(r.EvaluatorConfirms);
        Assert.Contains(r.Reasons, x => x.Contains("one-year deadline") && x.Contains("September 1, 2027"));
    }

    [Fact]
    public void A_four_credit_quarter_course_is_eligible_at_2_66_with_the_explanation()
    {
        var r = Run(Course("B+", 4m, "quarter"));
        Assert.Equal(Eligibility.Eligible, r.Eligibility);
        Assert.Equal(2.66m, r.BuCredits);
        Assert.Contains(r.Reasons, x => x.Contains("2.66") && x.Contains("two-thirds"));
    }

    [Fact]
    public void Every_transferred_course_carries_the_hub_note()
    {
        Assert.Contains("Hub units", Assert.Single(Run(Course("A")).Notes));
        Assert.Single(Run(Course("D")).Notes);        // also when it fails, so the student is never surprised
        Assert.Single(Run(Course("P")).Notes);
    }

    // ---- the grade floor ----

    [Theory]
    [InlineData("C-")] [InlineData("D")] [InlineData("F")] [InlineData("W")] [InlineData("I")] [InlineData("NR")]
    public void A_grade_below_C_is_not_eligible_but_an_evaluator_still_confirms(string grade)
    {
        var r = Run(Course(grade));
        Assert.Equal(Eligibility.NotEligible, r.Eligibility);
        Assert.Null(r.BuCredits);
        Assert.True(r.EvaluatorConfirms);
    }

    [Fact]
    public void C_exactly_is_enough() => Assert.Equal(Eligibility.Eligible, Run(Course("C")).Eligibility);

    // ---- cases a person must decide ----

    [Theory]
    [InlineData("P")] [InlineData("CR")] [InlineData("T")] [InlineData("72")] [InlineData("1,7")]
    public void Pass_fail_transferred_in_and_unmapped_grades_need_review(string grade)
    {
        var r = Run(Course(grade));
        Assert.Equal(Eligibility.NeedsReview, r.Eligibility);
        Assert.False(r.EvaluatorConfirms);
    }

    [Theory]
    [InlineData("unknown")]
    [InlineData("other")]
    public void A_good_grade_with_an_unknown_calendar_needs_review_and_is_not_converted(string calendar)
    {
        var r = Run(Course("A", 4m, calendar));
        Assert.Equal(Eligibility.NeedsReview, r.Eligibility);
        Assert.Null(r.BuCredits);
    }

    [Fact]
    public void An_unconfirmed_conversion_ratio_needs_review_but_still_shows_the_proposed_credits()
    {
        var r = Run(Course("A", 3m, "trimester"));
        Assert.Equal(Eligibility.NeedsReview, r.Eligibility);
        Assert.Equal(2.00m, r.BuCredits);
    }

    // ---- unfinished and non-credit work ----

    [Theory]
    [InlineData("IP")] [InlineData("PR")]
    public void An_in_progress_course_waits_for_the_final_grade(string grade)
    {
        var r = Run(Course(grade, 3m, "semester", earned: 0m));
        Assert.Equal(Eligibility.PendingFinalGrade, r.Eligibility);
        Assert.Null(r.BuCredits);
    }

    [Fact]
    public void A_course_with_no_grade_and_no_earned_credit_waits()
    {
        var r = Run(new CourseInput("CSCI 7430", "Master's Thesis", 3m, 0m, null, null, "unknown"));
        Assert.Equal(Eligibility.PendingFinalGrade, r.Eligibility);
    }

    [Fact]
    public void An_audited_course_earns_nothing_and_gets_no_hub_note()
    {
        var r = Run(Course("AU"));
        Assert.Equal(Eligibility.NoCredit, r.Eligibility);
        Assert.Empty(r.Notes);
    }

    [Theory]
    [InlineData(CourseKind.Remedial, "Remedial")]
    [InlineData(CourseKind.NonCredit, "Non-credit")]
    public void Remedial_and_non_credit_courses_earn_nothing(CourseKind kind, string phrase)
    {
        var r = Run(Course("A", kind: kind));
        Assert.Equal(Eligibility.NoCredit, r.Eligibility);
        Assert.Contains(r.Reasons, x => x.StartsWith(phrase));
        Assert.Empty(r.Notes);
    }

    // ---- the one-year deadline ----

    [Fact]
    public void A_passed_deadline_makes_a_good_course_not_eligible_and_says_when()
    {
        var r = Run(Course("A"), today: new DateOnly(2027, 9, 2));
        Assert.Equal(Eligibility.NotEligible, r.Eligibility);
        Assert.True(r.EvaluatorConfirms);
        Assert.Contains(r.Reasons, x => x.Contains("passed on September 1, 2027") && x.Contains("approximately"));
    }

    [Fact]
    public void On_the_deadline_day_the_course_is_still_eligible() =>
        Assert.Equal(Eligibility.Eligible, Run(Course("A"), today: new DateOnly(2027, 9, 1)).Eligibility);

    [Fact]
    public void Without_a_start_term_the_deadline_is_skipped_and_the_reason_says_so()
    {
        var r = Run(Course("A"), new StudentInput(null));
        Assert.Equal(Eligibility.Eligible, r.Eligibility);
        Assert.Null(r.Deadline);
        Assert.Contains(r.Reasons, x => x.Contains("start term is not on file"));
    }

    // ---- how rules combine ----

    [Fact]
    public void Waiting_for_a_grade_beats_every_other_outcome() =>
        Assert.Equal(Eligibility.PendingFinalGrade, Run(Course("PR", 3m, "unknown", earned: 0m), today: new DateOnly(2030, 1, 1)).Eligibility);

    [Fact]
    public void Not_eligible_beats_needs_review() =>
        Assert.Equal(Eligibility.NotEligible, Run(Course("F", 4m, "unknown")).Eligibility);

    [Fact]
    public void Needs_review_beats_eligible() =>
        Assert.Equal(Eligibility.NeedsReview, Run(Course("A", 4m, "unknown")).Eligibility);

    [Fact]
    public void A_recorded_failure_word_is_not_eligible_even_with_a_mark_that_looks_fine() =>
        Assert.Equal(Eligibility.NotEligible, Run(Course("72", result: "Fail")).Eligibility);

    [Fact]
    public void The_same_input_always_gives_the_same_answer()
    {
        var a = Run(Course("B", 4m, "quarter"));
        var b = Run(Course("B", 4m, "quarter"));
        Assert.Equal(a.Eligibility, b.Eligibility);
        Assert.Equal(a.BuCredits, b.BuCredits);
        Assert.Equal(a.Reasons, b.Reasons);
    }

    [Fact]
    public void Every_outcome_explains_itself_in_words()
    {
        foreach (var grade in new[] { "A", "D", "P", "IP", "AU", "72" })
        {
            var r = Run(Course(grade));
            Assert.NotEmpty(r.Reasons);
            Assert.All(r.Reasons, x => Assert.False(string.IsNullOrWhiteSpace(x)));
        }
    }
}

public class RulesConfigTests
{
    private static RulesConfig From(params (string Key, string Value, bool Confirmed)[] rows) => RulesConfig.FromSettings(rows);

    [Fact]
    public void No_rows_gives_the_defaults()
    {
        var c = From();
        Assert.Equal(RulesConfig.Default.Rounding, c.Rounding);
        Assert.Equal("C", c.MinimumGrade);
        Assert.Equal(12, c.DeadlineMonths);
        Assert.Equal([60, 30, 7], c.ReminderDays);
        Assert.Equal(new CreditRatio(2m, 3m, true), c.Ratios["quarter"]);
    }

    [Fact]
    public void Rows_override_the_defaults_and_keep_their_confirmed_flag()
    {
        var c = From(("credits.ratio.quarter", "3/4", false), ("credits.rounding", "round", true), ("grade.minimum", "b-", true),
            ("deadline.months", "18", true), ("deadline.reminder_days", "90, 14", true), ("term.start.fall", "08-25", true), ("hub.note", "No Hub units.", true));
        Assert.Equal(new CreditRatio(3m, 4m, false), c.Ratios["quarter"]);
        Assert.Equal(CreditRounding.Round, c.Rounding);
        Assert.Equal("B-", c.MinimumGrade);
        Assert.Equal(18, c.DeadlineMonths);
        Assert.Equal([90, 14], c.ReminderDays);
        Assert.Equal(new TermStart(8, 25, true), c.TermStarts["fall"]);
        Assert.Equal("No Hub units.", c.HubNote);
    }

    [Fact]
    public void Keys_are_case_insensitive_and_a_plain_number_is_a_ratio_of_one()
    {
        var c = From(("CREDITS.RATIO.SEMESTER", "1", true));
        Assert.Equal(new CreditRatio(1m, 1m, true), c.Ratios["semester"]);
    }

    [Theory]
    [InlineData("credits.ratio.quarter", "two thirds")]
    [InlineData("credits.ratio.quarter", "0/3")]
    [InlineData("credits.ratio.quarter", "-2/3")]
    [InlineData("deadline.months", "0")]
    [InlineData("deadline.months", "soon")]
    [InlineData("deadline.reminder_days", "a,b")]
    [InlineData("term.start.fall", "13-01")]
    [InlineData("term.start.fall", "September")]
    public void An_unreadable_value_keeps_the_default_instead_of_breaking_the_rules(string key, string value)
    {
        var c = From((key, value, true));
        Assert.Equal(RulesConfig.Default.Ratios["quarter"], c.Ratios["quarter"]);
        Assert.Equal(12, c.DeadlineMonths);
        Assert.Equal([60, 30, 7], c.ReminderDays);
        Assert.Equal(RulesConfig.Default.TermStarts["fall"], c.TermStarts["fall"]);
    }

    [Fact]
    public void A_changed_setting_really_changes_the_result()
    {
        var c = From(("credits.ratio.quarter", "3/4", true));
        Assert.Equal(3.00m, CreditConverter.Convert(4m, "quarter", c).BuCredits);
    }
}

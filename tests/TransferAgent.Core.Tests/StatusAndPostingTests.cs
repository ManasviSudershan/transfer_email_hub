using TransferAgent.Core.Decisions;
using TransferAgent.Core.Routing;
using TransferAgent.Core.Status;

namespace TransferAgent.Core.Tests;

public class StatusAndPostingTests
{
    private static StatusCourse C(string code, CourseState state, decimal? credits = null, string? bu = null, string? note = null, DateTime? since = null) =>
        new(code, "Title " + code, "Lakeshore Community College", state, credits, bu, bu is null ? null : "BU title", note, since);

    // --- status ---

    [Fact]
    public void Courses_are_sorted_into_secured_pending_and_not_accepted_and_credit_is_added_up()
    {
        var s = StatusReport.Build([C("A", CourseState.Secured, 4, "CAS CS 111"), C("B", CourseState.Elective, 2.66m), C("C", CourseState.Denied, note: "no"), C("D", CourseState.NotEligible, note: "grade"),
            C("E", CourseState.WithEvaluator), C("F", CourseState.AwaitingSyllabus), C("G", CourseState.NeedsStudent), C("H", CourseState.Reviewing)]);
        Assert.Equal(2, s.Secured.Count);
        Assert.Equal(2, s.NotAccepted.Count);
        Assert.Equal(4, s.Pending.Count);
        Assert.Equal(6.66m, s.SecuredCredits);
        Assert.Equal(4, s.Decided);
        Assert.Equal(8, s.Total);
        Assert.False(s.Complete);
        Assert.Equal("4 of 8 courses decided", StatusReport.Headline(s));
    }

    [Fact]
    public void The_headline_says_when_everything_is_decided_or_there_is_nothing()
    {
        Assert.Equal("All 2 courses decided", StatusReport.Headline(StatusReport.Build([C("A", CourseState.Secured, 4), C("B", CourseState.Denied)])));
        Assert.Equal("No courses yet", StatusReport.Headline(StatusReport.Build([])));
        Assert.Equal("0 of 1 course decided", StatusReport.Headline(StatusReport.Build([C("A", CourseState.WithEvaluator)])));
    }

    [Fact]
    public void Pending_lines_say_what_is_needed_and_how_long_it_has_been()
    {
        var today = new DateTime(2026, 11, 10);
        Assert.Equal("A Title A: waiting for your syllabus for 9 days", StatusReport.PendingLine(C("A", CourseState.AwaitingSyllabus, since: new DateTime(2026, 11, 1)) with { Code = "A", Title = "Title A" }, today).Replace("A Title A", "A Title A"));
        Assert.Contains("with a BU faculty member since today", StatusReport.PendingLine(C("B", CourseState.WithEvaluator, since: today), today));
        Assert.Contains("asked you a question", StatusReport.PendingLine(C("C", CourseState.NeedsStudent), today));
        Assert.Contains("for 1 day ", StatusReport.PendingLine(C("D", CourseState.WithEvaluator, since: today.AddDays(-1)), today) + " ");
    }

    [Fact]
    public void Secured_lines_distinguish_a_BU_course_from_elective_credit()
    {
        Assert.Equal("CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112 BU title, 4 credits",
            StatusReport.SecuredLine(new("CIS 210", "Data Structures", "Lakeshore Community College", CourseState.Secured, 4m, "CAS CS 112", "BU title", null, null)));
        Assert.Equal("CS 12 Intro (Harbor College) -> elective credit, 2.66 credits",
            StatusReport.SecuredLine(new("CS 12", "Intro", "Harbor College", CourseState.Elective, 2.66m, null, null, null, null)));
    }

    // --- degree progress ---

    private static readonly IReadOnlyList<BuRequirement> Catalog =
    [
        new("CAS CS 111", "Intro 1", "Computer Science", "Core (Group A)"), new("CAS CS 112", "Intro 2", "Computer Science", "Core (Group A)"),
        new("CAS CS 320", "Languages", "Computer Science", "Group C (BU only)"), new("CAS CS 350", "Systems", "Computer Science", "Group C (BU only)"),
        new("CAS MA 123", "Calculus", "Mathematics", "Lower division"),
    ];

    [Fact]
    public void The_degree_block_lists_satisfied_and_pending_requirements_of_the_program_and_what_must_be_taken_at_BU()
    {
        var lines = DegreeProgress.Build("Computer Science", Catalog, ["cas cs 112"], ["CAS CS 111"], "BU only");
        Assert.Contains("CAS CS 112 Intro 2 (Core (Group A)): satisfied by transfer credit", lines);
        Assert.Contains("CAS CS 111 Intro 1 (Core (Group A)): pending the faculty decision", lines);
        Assert.Contains("CAS CS 320, CAS CS 350 must be taken at BU (not transferable)", lines);
        Assert.DoesNotContain(lines, l => l.Contains("CAS MA 123"));   // another program
    }

    [Fact]
    public void A_course_that_is_both_satisfied_and_pending_is_shown_once_as_satisfied_and_no_program_means_no_block()
    {
        var lines = DegreeProgress.Build("Computer Science", Catalog, ["CAS CS 112"], ["CAS CS 112"], "BU only");
        Assert.Single(lines, l => l.Contains("CAS CS 112"));
        Assert.Empty(DegreeProgress.Build(null, Catalog, ["CAS CS 112"], [], "BU only"));
        Assert.Empty(DegreeProgress.Build("  ", Catalog, [], [], "BU only"));
    }

    // --- posting CSV ---

    private static PostingRow Row(string title = "Data Structures", string student = "Jordan Lee") =>
        new("U10000001", student, "BU-TC-2026-0001", "Lakeshore Community College", "CIS 210", title, "Spring Semester 2026", 4m, "CAS CS 112", "Intro 2", 4m, "T", "dr@bu.edu", new DateTime(2026, 11, 3), "evaluator decision");

    [Fact]
    public void The_csv_has_a_header_and_one_line_per_course_with_the_agreed_columns()
    {
        var csv = PostingCsv.Build([Row()]);
        var lines = csv.Split("\r\n", StringSplitOptions.RemoveEmptyEntries);
        Assert.Equal(2, lines.Length);
        Assert.Equal("bu_id,student_name,case_id,transfer_school,transfer_course,transfer_title,term,transfer_credits,bu_course,bu_title,bu_credits_awarded,grade,approved_by,decision_date,decision_source", lines[0]);
        Assert.Equal("U10000001,Jordan Lee,BU-TC-2026-0001,Lakeshore Community College,CIS 210,Data Structures,Spring Semester 2026,4,CAS CS 112,Intro 2,4.00,T,dr@bu.edu,2026-11-03,evaluator decision", lines[1]);
    }

    [Theory]
    [InlineData("=HYPERLINK(\"http://x\")", "\"'=HYPERLINK(\"\"http://x\"\")\"")]
    [InlineData("+cmd|' /C calc'!A0", "'+cmd|' /C calc'!A0")]
    [InlineData("@SUM(A1)", "'@SUM(A1)")]
    [InlineData("-2+3", "'-2+3")]
    [InlineData("Plain, with comma", "\"Plain, with comma\"")]
    [InlineData("say \"hi\"", "\"say \"\"hi\"\"\"")]
    [InlineData("two\nlines", "two lines")]
    [InlineData("-5", "-5")]
    [InlineData("", "")]
    [InlineData(null, "")]
    public void A_cell_can_not_run_as_a_spreadsheet_formula_and_is_quoted_when_needed(string? value, string expected) => Assert.Equal(expected, PostingCsv.Cell(value));

    [Fact]
    public void A_hostile_course_title_or_name_is_neutralised_in_the_file()
    {
        var csv = PostingCsv.Build([Row(title: "=1+1", student: "@evil")]);
        Assert.Contains(",'=1+1,", csv);
        Assert.Contains(",'@evil,", csv);
    }

    // --- POSTED command ---

    [Fact]
    public void Posted_lines_are_read_from_the_staff_words_only_in_any_letter_case()
    {
        var ids = PostedCommand.Parse("POSTED BU-TC-2026-0042\nposted bu-tc-2026-0043\nThanks\n\nOn Mon the system wrote:\n> POSTED BU-TC-2026-0099", null);
        Assert.Equal(["BU-TC-2026-0042", "BU-TC-2026-0043"], ids);
        Assert.Equal(["BU-TC-2026-0050"], PostedCommand.Parse("", "POSTED BU-TC-2026-0050"));
        Assert.Equal(["BU-TC-2026-0042"], PostedCommand.Parse("POSTED BU-TC-2026-0042 POSTED BU-TC-2026-0042", null));
    }

    [Theory]
    [InlineData("I have not POSTED yet")]
    [InlineData("posted BU-TC-26-1")]
    [InlineData("> POSTED BU-TC-2026-0042")]
    [InlineData("We POSTED-BU-TC-2026-0042")]
    [InlineData("")]
    [InlineData(null)]
    public void Other_text_is_not_a_posted_command(string? body) => Assert.False(PostedCommand.Has(body, null));

    // --- routing ---

    private static InboundFacts Facts(bool posted, bool staff, bool evaluator = false, bool authPassed = true, CaseTagStatus tag = CaseTagStatus.None) =>
        new(AutoMailVerdict.Normal, authPassed, false, false, false, evaluator ? SenderRole.Evaluator : SenderRole.Unknown, false, false, tag, false, posted, staff);

    [Fact]
    public void A_posted_reply_from_staff_closes_and_from_anyone_else_is_quarantined()
    {
        var ok = Router.RouteInbound(Facts(posted: true, staff: true));
        Assert.Equal("R11", ok.Rule); Assert.Equal(RouteAction.ClosePosted, ok.Action); Assert.Equal("closed", ok.StatusKey);
        var forged = Router.RouteInbound(Facts(posted: true, staff: false));
        Assert.Equal("R11b", forged.Rule); Assert.Equal("quarantine", forged.StatusKey);
        // a staff address that is also an evaluator still works: the staff fact decides, not the role
        Assert.Equal("R11", Router.RouteInbound(Facts(posted: true, staff: true, evaluator: true)).Rule);
    }

    [Fact]
    public void Failed_authentication_still_comes_first_and_ordinary_mail_is_not_affected()
    {
        Assert.Equal("R2", Router.RouteInbound(Facts(posted: true, staff: true, authPassed: false)).Rule);
        Assert.NotEqual("R11", Router.RouteInbound(Facts(posted: false, staff: true)).Rule);
    }
}

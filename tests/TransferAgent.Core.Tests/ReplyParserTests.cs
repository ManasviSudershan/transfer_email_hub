using TransferAgent.Core.Decisions;

namespace TransferAgent.Core.Tests;

public class ReplyParserTests
{
    private static readonly IReadOnlyList<PacketItemInfo> Items =
    [
        new(1, "CIS 210", "Data Structures", 4m),
        new(2, "CS 12", "Introduction to Programming", 2.66m),
        new(3, "BIOL 220", "Cell and Genetic Biology", 4m),
    ];

    private static readonly IReadOnlyList<(string Code, decimal? Credits, bool BuOnly)> Catalog =
    [
        ("CAS CS 111", 4m, false), ("CAS CS 112", 4m, false), ("CAS CS 320", 4m, true), ("CAS BI 108", 4m, false), ("CAS MA 123", 4m, false), ("CAS PS 123", 4m, false),
    ];

    [Fact]
    public void One_line_per_course_is_read_in_every_action()
    {
        var r = ReplyParser.Parse("C1: APPROVE CAS CS 112\nC2: ELECTIVE 2.66\nC3: DENY  reason: no laboratory\nC4: INFO please send the lab manual");
        Assert.Equal(4, r.Lines.Count);
        Assert.Equal([DecisionAction.Approve, DecisionAction.Elective, DecisionAction.Deny, DecisionAction.Info], r.Lines.Select(l => l.Action));
        Assert.Equal("CAS CS 112", r.Lines[0].Argument);
        Assert.Equal("reason: no laboratory", r.Lines[2].Argument);
        Assert.Empty(r.Unreadable);
        Assert.False(r.IsConfirm);
    }

    [Theory]
    [InlineData("c1: approve cas cs 112")]
    [InlineData("C1 : APPROVE CAS CS 112")]
    [InlineData("C1 - APPROVE CAS CS 112")]
    [InlineData("C1) approved CAS CS 112")]
    [InlineData("- C1: APPROVE: CAS CS 112")]
    [InlineData("  • C1: Approve CAS CS 112  ")]
    public void Letter_case_spacing_bullets_and_separators_do_not_matter(string line)
    {
        var r = ReplyParser.Parse(line);
        Assert.Single(r.Lines);
        Assert.Equal(1, r.Lines[0].ItemNo);
        Assert.Equal(DecisionAction.Approve, r.Lines[0].Action);
        Assert.Equal("CAS CS 112", r.Lines[0].Argument, ignoreCase: true);
    }

    [Fact]
    public void Quoted_text_of_the_packet_and_everything_below_a_reply_header_is_ignored()
    {
        const string body = "C1: APPROVE CAS CS 112\n\nThanks\n\nOn Mon, 2 Nov 2026 at 10:00, BU Transfer <x@y> wrote:\n> C2: DENY\n> C3: INFO what\nC4: DENY";
        var r = ReplyParser.Parse(body);
        Assert.Single(r.Lines);
        Assert.Equal("C1: APPROVE CAS CS 112", r.Lines[0].Raw);

        var quoted = ReplyParser.Parse("> C1: ELECTIVE 4\n> C2: DENY\nC2: APPROVE CAS CS 111");
        Assert.Single(quoted.Lines);
        Assert.Equal(2, quoted.Lines[0].ItemNo);
        Assert.Equal("", ReplyParser.OwnText("From: someone\nC1: APPROVE CAS CS 112"));
    }

    [Theory]
    [InlineData("CONFIRM")]
    [InlineData("confirm")]
    [InlineData("Confirmed.")]
    [InlineData("Yes, confirm\n\nThanks, Casey")]
    [InlineData("CONFIRM\n> C1: APPROVE CAS CS 112")]
    public void A_bare_confirm_is_a_confirm(string body) => Assert.True(ReplyParser.Parse(body).IsConfirm);

    [Theory]
    [InlineData("I do not confirm this one")]
    [InlineData("C1: APPROVE CAS CS 112\nCONFIRM")]
    [InlineData("please confirm with the department first")]
    [InlineData("")]
    [InlineData(null)]
    public void Confirm_must_stand_alone_at_the_start(string? body) => Assert.False(ReplyParser.Parse(body).IsConfirm);

    [Fact]
    public void A_line_that_starts_like_an_item_but_says_something_else_is_reported_not_guessed()
    {
        var r = ReplyParser.Parse("C1: MAYBE later\nC2: APPROVE CAS CS 111");
        Assert.Single(r.Lines);
        Assert.Equal(["C1: MAYBE later"], r.Unreadable);
    }

    [Fact]
    public void Approve_accepts_the_full_code_or_an_unambiguous_short_one_and_ignores_case_and_spacing()
    {
        string? Resolve(string text) => ReplyParser.Validate(ReplyParser.Parse($"C1: APPROVE {text}").Lines, Items, Catalog).Decisions.SingleOrDefault()?.BuCourse;
        Assert.Equal("CAS CS 112", Resolve("CAS CS 112"));
        Assert.Equal("CAS CS 112", Resolve("cas cs112"));
        Assert.Equal("CAS CS 112", Resolve("CS 112"));
        Assert.Null(Resolve("CS 999"));
        Assert.Null(Resolve(""));
    }

    [Fact]
    public void A_BU_only_course_an_unknown_item_and_bad_credits_are_refused_with_a_reason()
    {
        var check = ReplyParser.Validate(ReplyParser.Parse(
            "C1: APPROVE CAS CS 320\nC7: DENY\nC2: ELECTIVE 4\nC3: ELECTIVE 0\nC3: INFO").Lines, Items, Catalog);
        Assert.Empty(check.Decisions);
        Assert.Contains(check.Errors, e => e.Contains("C1") && e.Contains("can only be taken at BU"));
        Assert.Contains(check.Errors, e => e.Contains("no C7"));
        Assert.Contains(check.Errors, e => e.StartsWith("C2") && e.Contains("more than the 2.66"));
        Assert.Contains(check.Errors, e => e.StartsWith("C3") && e.Contains("how many elective credits"));
        Assert.Contains(check.Errors, e => e.StartsWith("C3") && e.Contains("INFO needs your question"));
    }

    [Fact]
    public void Elective_without_a_number_means_the_credits_the_course_earns_and_a_later_line_for_the_same_course_wins()
    {
        var check = ReplyParser.Validate(ReplyParser.Parse("C2: ELECTIVE\nC1: APPROVE CAS CS 111\nC1: APPROVE CAS CS 112").Lines, Items, Catalog);
        Assert.Equal(2.66m, check.Decisions.Single(d => d.ItemNo == 2).Credits);
        Assert.Equal("CAS CS 112", check.Decisions.Single(d => d.ItemNo == 1).BuCourse);
        Assert.Equal(2, check.Decisions.Count);
    }

    [Fact]
    public void Deny_keeps_the_reason_without_its_label_and_info_keeps_the_question()
    {
        var check = ReplyParser.Validate(ReplyParser.Parse("C1: DENY reason: no lab\nC2: DENY\nC3: INFO Does it include a lab?").Lines, Items, Catalog);
        Assert.Equal("no lab", check.Decisions[0].Text);
        Assert.True(string.IsNullOrEmpty(check.Decisions[1].Text));
        Assert.Equal("Does it include a lab?", check.Decisions[2].Text);
    }

    [Fact]
    public void A_short_code_that_fits_two_BU_courses_is_not_guessed()
    {
        var cat = new List<(string, decimal?, bool)> { ("CAS MA 123", 4m, false), ("CAS PS 123", 4m, false) };
        var check = ReplyParser.Validate(ReplyParser.Parse("C1: APPROVE 123").Lines, Items, cat);
        Assert.Empty(check.Decisions);
        Assert.Contains(check.Errors, e => e.Contains("more than one BU course"));
    }
}

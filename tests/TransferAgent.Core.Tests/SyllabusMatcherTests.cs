using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Routing;

namespace TransferAgent.Core.Tests;

public class SyllabusMatcherTests
{
    private static readonly SyllabusCandidate Cis = new(1, 10, "CIS 210");
    private static readonly SyllabusCandidate Bio = new(2, 11, "BIOL 220");
    private static readonly SyllabusCandidate Cs12 = new(3, 12, "CS 12");
    private static readonly SyllabusCandidate Cs120 = new(4, 13, "CS 120");
    private static readonly SyllabusCandidate Ua = new(5, 14, "CSCI-UA 202");

    [Theory]
    [InlineData("CIS 210.pdf", 1)]
    [InlineData("cis210.pdf", 1)]
    [InlineData("CIS_210_Syllabus_Fall2025.docx", 1)]
    [InlineData("Syllabus - BIOL-220.pdf", 2)]
    [InlineData("biol 220 syllabus (1).PDF", 2)]
    public void The_file_name_decides(string name, long request)
    {
        var d = SyllabusMatcher.Match(name, null, [Cis, Bio]);
        Assert.Equal(AttachKind.ByFileName, d.Kind);
        Assert.Equal(request, d.Candidate!.RequestId);
    }

    [Fact]
    public void A_code_is_matched_as_whole_words()
    {
        Assert.Equal(3, SyllabusMatcher.Match("CS 12.pdf", null, [Cs120, Cs12]).Candidate!.RequestId);
        Assert.Equal(4, SyllabusMatcher.Match("CS120.pdf", null, [Cs12, Cs120]).Candidate!.RequestId);
        Assert.False(SyllabusMatcher.Match("CS 1200.pdf", null, [Cs12, Cs120]).Attached);
    }

    [Fact]
    public void A_code_with_a_department_part_is_matched()
    {
        Assert.Equal(5, SyllabusMatcher.Match("CSCI-UA 202 syllabus.pdf", null, [Cis, Ua]).Candidate!.RequestId);
    }

    [Fact]
    public void Two_codes_in_the_name_are_not_guessed()
    {
        var d = SyllabusMatcher.Match("CIS 210 and BIOL 220.pdf", null, [Cis, Bio]);
        Assert.Equal(AttachKind.Ambiguous, d.Kind);
        Assert.False(d.Attached);
    }

    [Fact]
    public void No_code_in_the_name_and_no_text_means_no_match()
    {
        Assert.Equal(AttachKind.None, SyllabusMatcher.Match("syllabus.pdf", null, [Cis, Bio]).Kind);
        Assert.Equal(AttachKind.None, SyllabusMatcher.Match("syllabus.pdf", "  ", [Cis, Bio]).Kind);
    }

    [Fact]
    public void The_top_of_the_document_is_the_second_look()
    {
        var d = SyllabusMatcher.Match("scan.pdf", "Lakeshore Community College\nBIOL 220 General Genetics\nFall 2025\nPrerequisite: CHEM 101", [Cis, Bio]);
        Assert.Equal(AttachKind.ByContent, d.Kind);
        Assert.Equal(2, d.Candidate!.RequestId);
    }

    [Fact]
    public void A_course_named_only_far_down_the_document_does_not_count()
    {
        var text = new string('x', 2000) + " CIS 210";
        Assert.Equal(AttachKind.None, SyllabusMatcher.Match("scan.pdf", text, [Cis, Bio]).Kind);
    }

    [Fact]
    public void The_file_name_wins_over_the_text()
    {
        var d = SyllabusMatcher.Match("CIS 210.pdf", "BIOL 220 General Genetics", [Cis, Bio]);
        Assert.Equal(AttachKind.ByFileName, d.Kind);
        Assert.Equal(1, d.Candidate!.RequestId);
    }

    [Fact]
    public void Only_open_courses_are_candidates()
    {
        Assert.False(SyllabusMatcher.Match("CIS 210.pdf", null, [Bio]).Attached);
    }

    [Fact]
    public void Two_requests_with_the_same_code_cannot_be_told_apart()
    {
        var other = new SyllabusCandidate(9, 99, "CIS 210");
        Assert.Equal(AttachKind.Ambiguous, SyllabusMatcher.Match("CIS 210.pdf", null, [Cis, other]).Kind);
    }

    [Fact]
    public void Links_next_to_a_course_code_are_found_and_matched()
    {
        var body = "Hi,\nCIS 210 course page: https://catalog.example.edu/cis210.\nThanks";
        var links = SyllabusMatcher.Links(body);
        Assert.Single(links);
        Assert.Equal("https://catalog.example.edu/cis210", links[0].Url);   // the full stop is not part of the link
        Assert.True(SyllabusMatcher.HasCourseLink(body));
        Assert.Equal(1, SyllabusMatcher.MatchLink(links[0], [Cis, Bio]).Candidate!.RequestId);
    }

    [Fact]
    public void A_code_on_the_line_before_the_link_counts()
    {
        var links = SyllabusMatcher.Links("BIOL 220:\nhttps://catalog.example.edu/biol220");
        Assert.Equal(2, SyllabusMatcher.MatchLink(links[0], [Cis, Bio]).Candidate!.RequestId);
    }

    [Theory]
    [InlineData("Thanks!\n--\nAlex Student https://example.test/profile")]
    [InlineData("> CIS 210 https://old.example.test/quoted\nthanks")]
    [InlineData("see https://example.test")]
    [InlineData("")]
    [InlineData(null)]
    public void A_link_without_a_course_code_is_not_a_syllabus(string? body) => Assert.False(SyllabusMatcher.HasCourseLink(body));

    [Fact]
    public void A_link_beside_two_codes_is_not_guessed()
    {
        var links = SyllabusMatcher.Links("CIS 210 and BIOL 220 https://catalog.example.edu/all");
        Assert.Equal(AttachKind.Ambiguous, SyllabusMatcher.MatchLink(links[0], [Cis, Bio]).Kind);
    }

    private static InboundFacts Facts(bool document = false, bool link = false, bool attachment = false) =>
        new(AutoMailVerdict.Normal, true, false, attachment, document, SenderRole.Student, false, false, CaseTagStatus.OwnedBySender, link);

    [Fact]
    public void A_course_link_without_a_file_is_routed_to_syllabus_intake()
    {
        Assert.Equal("R4", Router.RouteInbound(Facts(link: true)).Rule);
        Assert.Equal("R9", Router.RouteInbound(Facts()).Rule);
        Assert.Equal("R4", Router.RouteInbound(Facts(document: true, attachment: true)).Rule);
    }
}

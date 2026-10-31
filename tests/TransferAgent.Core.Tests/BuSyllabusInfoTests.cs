using TransferAgent.Core.Equivalency;

namespace TransferAgent.Core.Tests;

public class BuSyllabusInfoTests
{
    [Theory]
    [InlineData("CAS_CS_112_Syllabus.pdf", "CAS CS 112")]
    [InlineData("CAS_BI_107_Syllabus.pdf", "CAS BI 107")]
    [InlineData("cas_ma_123_syllabus.PDF", "CAS MA 123")]
    [InlineData("CAS_PS_336.pdf", "CAS PS 336")]
    [InlineData("CAS CS 320 Syllabus.pdf", "CAS CS 320")]
    public void The_course_code_is_read_from_a_BU_file_name(string file, string code) => Assert.Equal(code, BuSyllabusInfo.CodeFromFileName(file));

    [Theory]
    [InlineData("BIOL 220.pdf")]
    [InlineData("CIS 210.pdf")]
    [InlineData("notes.pdf")]
    [InlineData("Lakeshore_CC_Transcript_Jordan_Lee.pdf")]
    public void Other_files_are_not_BU_syllabus_names(string file) => Assert.Null(BuSyllabusInfo.CodeFromFileName(file));

    [Fact]
    public void The_first_page_gives_code_title_term_units_and_version()
    {
        const string text = "BOSTON UNIVERSITY\nCollege of Arts & Sciences  Department of Computer Science\nCAS CS 112: Introduction to Computer Science 2\nCourse Syllabus  Fall 2026  4 Units\nVersion 1.0 - sample syllabus with synthetic data\n1. COURSE INFORMATION";
        var h = BuSyllabusInfo.ParseHeader(text);
        Assert.Equal("CAS CS 112", h.Code);
        Assert.Equal("Introduction to Computer Science 2", h.Title);
        Assert.Equal("Fall 2026", h.Term);
        Assert.Equal(4m, h.Units);
        Assert.Equal("1.0", h.Version);
    }

    [Fact]
    public void A_page_without_that_header_gives_nothing_rather_than_a_guess()
    {
        var h = BuSyllabusInfo.ParseHeader("Some other document\nWeek 1: topics");
        Assert.Null(h.Code); Assert.Null(h.Term); Assert.Null(h.Units); Assert.Null(h.Version);
    }

    [Theory]
    [InlineData("CAS CS 112: Intro\nCourse Syllabus • Fall 2026 • 4 Units\nVersion 1.0", "Fall 2026")]
    [InlineData("CAS CS 112: Intro\nCourse Syllabus | Spring 2027 | 4 Units", "Spring 2027")]
    [InlineData("CAS CS 112: Intro\nCourse Syllabus - Fall 2026 - 4 Units", "Fall 2026")]
    public void Separators_around_the_term_are_not_part_of_it(string text, string term) => Assert.Equal(term, BuSyllabusInfo.ParseHeader(text).Term);
}

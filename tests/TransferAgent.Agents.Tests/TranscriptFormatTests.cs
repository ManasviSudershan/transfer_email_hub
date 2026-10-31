using System.Text.Json;
using TransferAgent.Agents.Documents;

namespace TransferAgent.Agents.Tests;

// One test per synthetic layout (Cases D, E, F; A and C have their own tests): every course of the answer key must come out as one
// line holding its code, its title and its credits and grade exactly as printed, and a plain table must raise no layout warning.
public class TranscriptFormatTests
{
    private static string Dir()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "TransferAgent.slnx"))) dir = dir.Parent;
        Assert.NotNull(dir);
        return Path.Combine(dir!.FullName, "data", "synthetic", "transcripts");
    }

    [Theory]
    [InlineData("Thornbury_University_Transcript_Amelia_Whitcombe.pdf", "Case_D_expected.json", 1)]
    [InlineData("TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", "Case_E_expected.json", 1)]
    [InlineData("Cedar_Valley_Transcript_Marcus_Okoye.pdf", "Case_F_expected.json", 2)]
    public void Every_course_row_is_whole_and_no_layout_warning_is_raised(string pdf, string key, int pages)
    {
        var result = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(Dir(), pdf)));
        Assert.True(result.Success, result.Error);
        Assert.False(result.LooksScanned);
        Assert.Equal(pages, result.PagesRead);
        Assert.Empty(result.Warnings);

        var courses = JsonDocument.Parse(File.ReadAllText(Path.Combine(Dir(), key))).RootElement.GetProperty("courses").EnumerateArray().ToList();
        var lines = result.Text.Split('\n').Select(l => l.Trim()).ToList();

        foreach (var c in courses)
        {
            var code = c.GetProperty("code").GetString()!;
            var title = c.GetProperty("title").GetString()!;
            var credits = c.GetProperty("credits").GetString()!;
            var grade = c.GetProperty("grade").GetString()!;

            var line = lines.FirstOrDefault(l => l.Contains(title));
            Assert.True(line is not null, $"no line holds the title \"{title}\"");
            var tokens = line!.Split([' ', '\t'], StringSplitOptions.RemoveEmptyEntries);

            var at = -1; // the parts of the code, in order (a subject and a number may be separate columns)
            foreach (var part in code.Split(' '))
            {
                var found = Array.IndexOf(tokens, part, at + 1);
                Assert.True(found > at, $"\"{line}\" lacks the code {code}");
                at = found;
            }
            Assert.True(tokens.Contains(credits), $"\"{line}\" lacks the credits {credits}");
            Assert.True(tokens.Contains(grade), $"\"{line}\" lacks the grade {grade}");
        }
    }

    [Fact]
    public void The_repeating_page_header_is_extracted_once_per_page_and_the_transfer_section_is_kept()
    {
        var text = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(Dir(), "Cedar_Valley_Transcript_Marcus_Okoye.pdf"))).Text;
        Assert.Equal(2, text.Split('\n').Count(l => l.Contains("CEDAR VALLEY UNIVERSITY - OFFICIAL TRANSCRIPT")));
        Assert.Contains("Transfer Credit Accepted", text);
        Assert.Contains("Lakeview Community College", text);
    }
}

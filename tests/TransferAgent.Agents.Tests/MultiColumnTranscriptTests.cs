using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using TransferAgent.Agents.Documents;

namespace TransferAgent.Agents.Tests;

// Case C: the synthetic two-column graduate transcript (tools/SeedData). Stands in for real registrar printouts of that layout.
public class MultiColumnTranscriptTests
{
    private static string Dir()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "TransferAgent.slnx"))) dir = dir.Parent;
        Assert.NotNull(dir);
        return Path.Combine(dir!.FullName, "data", "synthetic", "transcripts");
    }

    [Fact]
    public void Every_course_row_is_whole_and_sits_under_its_own_term_heading()
    {
        var result = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(Dir(), "Northfield_State_Transcript_Riley_Parker.pdf")));
        Assert.True(result.Success, result.Error);
        Assert.False(result.LooksScanned);
        Assert.Empty(result.Warnings);

        var expected = JsonDocument.Parse(File.ReadAllText(Path.Combine(Dir(), "Case_C_expected.json"))).RootElement.GetProperty("courses")
            .EnumerateArray().Select(c => (
                Code: c.GetProperty("code").GetString()!,
                Title: c.GetProperty("title").GetString()!,
                Attempted: c.GetProperty("credits").GetDecimal(),
                Earned: c.GetProperty("credits_earned").GetDecimal(),
                Grade: c.TryGetProperty("grade", out var g) && g.ValueKind == JsonValueKind.String ? g.GetString() : null,
                Term: c.GetProperty("term").GetString()!)).ToList();

        // Walk the text top to bottom, remembering the latest term heading; collect every course row found under it.
        var term = "";
        var found = new List<(string Term, string Row)>();
        foreach (var line in result.Text.Split('\n').Select(l => l.Trim()))
        {
            if (Regex.IsMatch(line, @"^20\d\d (Fall|Spring)$")) term = line;
            else if (Regex.IsMatch(line, @"^[A-Z]{4}\s+\d{4}\s+\S")) found.Add((term, line));
        }

        Assert.Equal(expected.Count, found.Count);
        for (var i = 0; i < expected.Count; i++)
        {
            var e = expected[i];
            var parts = e.Code.Split(' ');
            var grade = e.Grade is null ? @"(\s+)" : $@"\s+{Regex.Escape(e.Grade)}\s+";
            var pattern = $@"^{parts[0]}\s+{parts[1]}\s+{Regex.Escape(e.Title)}\s+{e.Attempted.ToString("0.00", CultureInfo.InvariantCulture)}\s+{e.Earned.ToString("0.00", CultureInfo.InvariantCulture)}{grade}[0-9]+\.[0-9]{{3}}$";
            Assert.True(found[i].Term == e.Term, $"{e.Code} should be under \"{e.Term}\" but is under \"{found[i].Term}\"");
            Assert.True(Regex.IsMatch(found[i].Row, pattern), $"row {i + 1} is not whole: \"{found[i].Row}\"");
        }
    }

    [Fact]
    public void The_special_topic_line_stays_with_its_course_and_no_number_column_is_left_stranded()
    {
        var text = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(Dir(), "Northfield_State_Transcript_Riley_Parker.pdf"))).Text;
        var lines = text.Split('\n').Select(l => l.Trim()).ToList();

        var special = lines.FindIndex(l => l.StartsWith("CSCI   5300 Special Topics"));
        Assert.True(special >= 0);
        Assert.StartsWith("Course Topic:   Applied Machine Learning", lines[special + 1]);

        // a points value alone on a line would mean a column was peeled off from its rows
        Assert.DoesNotContain(lines, l => Regex.IsMatch(l, @"^[0-9]+\.[0-9]{3}$"));
    }
}

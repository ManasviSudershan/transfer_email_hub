using System.Globalization;
using System.Text;
using System.Text.Json;
using TransferAgent.Agents.Documents;

namespace TransferAgent.Agents.Tests;

public class PdfTextExtractorTests
{
    // ---------- the real Case A transcripts (task 1.5) ----------

    private static string TranscriptsDir()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "TransferAgent.slnx"))) dir = dir.Parent;
        Assert.NotNull(dir);
        var path = Path.Combine(dir!.FullName, "data", "synthetic", "transcripts");
        Assert.True(Directory.Exists(path), $"{path} not found. Generate it with: dotnet run --project tools/SeedData");
        return path;
    }

    [Theory]
    [InlineData("Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Lakeshore Community College")]
    [InlineData("Harbor_College_Transcript_Jordan_Lee.pdf", "Harbor College")]
    public void Every_course_of_a_real_transcript_comes_out_as_one_intact_line(string file, string institution)
    {
        var result = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(TranscriptsDir(), file)));

        Assert.True(result.Success, result.Error);
        Assert.False(result.LooksScanned);
        Assert.Equal(1, result.PagesRead);
        Assert.Empty(result.Warnings);
        Assert.Contains(institution, result.Text, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("Jordan", result.Text);
        Assert.Contains("Lee", result.Text);

        var expected = JsonDocument.Parse(File.ReadAllText(Path.Combine(TranscriptsDir(), "Case_A_expected.json"))).RootElement
            .EnumerateArray().Single(e => e.GetProperty("institution").GetString() == institution);
        var lines = result.Text.Split('\n').Select(l => l.TrimEnd('\r')).ToList();

        var checkedCourses = 0;
        foreach (var term in expected.GetProperty("terms").EnumerateArray())
        {
            Assert.Contains(term.GetProperty("term").GetString()!, result.Text, StringComparison.OrdinalIgnoreCase);
            foreach (var course in term.GetProperty("courses").EnumerateArray())
            {
                var code = course.GetProperty("code").GetString()!;
                var title = course.GetProperty("title").GetString()!;
                var grade = course.GetProperty("grade").GetString()!;
                var credits = course.GetProperty("credits").GetDecimal();

                var line = lines.SingleOrDefault(l => l.Contains(title));
                Assert.True(line is not null, $"no single line holds the title \"{title}\"");
                var tokens = line!.Split([' ', '\t'], StringSplitOptions.RemoveEmptyEntries);
                // Harbor prints subject and number in separate columns ("CS   12"), so check the parts in order, not one string.
                var at = -1;
                foreach (var part in code.Split(' '))
                {
                    var found = Array.IndexOf(tokens, part, at + 1);
                    Assert.True(found > at, $"\"{line}\" lacks the code {code}");
                    at = found;
                }
                Assert.True(tokens.Contains(grade), $"\"{line}\" lacks the grade {grade}");
                Assert.True(tokens.Any(t => decimal.TryParse(t, NumberStyles.Number, CultureInfo.InvariantCulture, out var d) && d == credits),
                    $"\"{line}\" lacks the credit value {credits}");
                checkedCourses++;
            }
        }
        Assert.True(checkedCourses > 0);
    }

    [Fact]
    public void The_two_transcripts_keep_their_different_vocabulary()
    {
        var lake = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(TranscriptsDir(), "Lakeshore_CC_Transcript_Jordan_Lee.pdf"))).Text;
        var harbor = PdfTextExtractor.Extract(File.ReadAllBytes(Path.Combine(TranscriptsDir(), "Harbor_College_Transcript_Jordan_Lee.pdf"))).Text;
        Assert.Contains("CREDITS", lake);
        Assert.Contains("Cumulative GPA 3.46", lake);
        Assert.Contains("QTR UNITS", harbor);
        Assert.Contains("Quarter GPA 3.30", harbor);
    }

    // ---------- hand-built PDFs: layout rules ----------

    private static PdfExtraction Read(params (double X, double Y, double Size, string Text)[][] pages) =>
        PdfTextExtractor.Extract(TestPdf.Build(pages));

    [Fact]
    public void Words_close_together_are_one_phrase_and_far_apart_are_columns()
    {
        var r = Read([(72, 700, 12, "Calculus I"), (300, 700, 12, "4.00"), (360, 700, 12, "A-")]);
        Assert.Contains("Calculus I   4.00   A-", r.Text);
    }

    [Fact]
    public void Lines_come_out_top_to_bottom_whatever_order_they_were_drawn_in()
    {
        var r = Read([(72, 500, 12, "third"), (72, 700, 12, "first"), (72, 600, 12, "second")]);
        var lines = r.Text.Split('\n').Select(l => l.Trim()).Where(l => !l.StartsWith("---")).ToList();
        Assert.Equal(["first", "second", "third"], lines);
    }

    [Fact]
    public void A_slightly_raised_word_stays_on_its_line()
    {
        var r = Read([(72, 700.0, 12, "Hello"), (110, 700.6, 12, "world")]);
        Assert.Contains("Hello world", r.Text);
    }

    [Fact]
    public void Pages_are_marked_and_kept_in_order()
    {
        var r = Read([(72, 700, 12, "alpha")], [(72, 700, 12, "beta")]);
        Assert.Equal(2, r.PageCount);
        Assert.True(r.Text.IndexOf("page 1 of 2", StringComparison.Ordinal) < r.Text.IndexOf("alpha", StringComparison.Ordinal));
        Assert.True(r.Text.IndexOf("alpha", StringComparison.Ordinal) < r.Text.IndexOf("page 2 of 2", StringComparison.Ordinal));
        Assert.True(r.Text.IndexOf("page 2 of 2", StringComparison.Ordinal) < r.Text.IndexOf("beta", StringComparison.Ordinal));
    }

    [Fact]
    public void Parentheses_and_backslashes_survive()
    {
        var r = Read([(72, 700, 12, @"CS 101 (Intro) a\b")]);
        Assert.Contains(@"CS 101 (Intro) a\b", r.Text);
    }

    // ---------- scans, damage and limits ----------

    [Fact]
    public void A_pdf_with_no_text_is_reported_as_a_probable_scan()
    {
        var r = Read([], []);
        Assert.True(r.Success);
        Assert.True(r.LooksScanned);
        Assert.Equal(0, r.CharCount);
        Assert.Contains(r.Warnings, w => w.Contains("scan"));
    }

    [Fact]
    public void A_pdf_with_only_a_few_stray_characters_is_still_a_probable_scan()
    {
        var r = Read([(72, 700, 12, "p. 1")]);
        Assert.True(r.LooksScanned);
    }

    [Theory]
    [InlineData("this is not a pdf at all")]
    [InlineData("%PDF-1.4 but then nothing useful")]
    [InlineData("")]
    public void Garbage_is_a_failed_result_not_an_exception(string content)
    {
        var r = PdfTextExtractor.Extract(Encoding.ASCII.GetBytes(content));
        Assert.False(r.Success);
        Assert.False(string.IsNullOrWhiteSpace(r.Error));
    }

    [Fact]
    public void A_truncated_real_pdf_never_throws()
    {
        var bytes = File.ReadAllBytes(Path.Combine(TranscriptsDir(), "Lakeshore_CC_Transcript_Jordan_Lee.pdf"));
        var r = PdfTextExtractor.Extract(bytes[..(bytes.Length / 2)]);
        Assert.True(r.Success || !string.IsNullOrWhiteSpace(r.Error));
    }

    [Fact]
    public void Only_the_first_pages_are_read_of_a_huge_pdf()
    {
        var pages = Enumerable.Range(0, PdfTextExtractor.MaxPages + 5).Select(i => new[] { (72.0, 700.0, 12.0, $"page content number {i} with enough text to count as a real page") }).ToArray();
        var r = Read(pages);
        Assert.Equal(PdfTextExtractor.MaxPages + 5, r.PageCount);
        Assert.Equal(PdfTextExtractor.MaxPages, r.PagesRead);
        Assert.Contains(r.Warnings, w => w.Contains("only the first"));
        Assert.DoesNotContain($"number {PdfTextExtractor.MaxPages + 1} ", r.Text);
    }

    [Fact]
    public async Task The_async_wrapper_returns_the_same_text()
    {
        var bytes = TestPdf.Build([[(72, 700, 12, "hello transcript")]]);
        Assert.Equal(PdfTextExtractor.Extract(bytes).Text, (await PdfTextExtractor.ExtractAsync(bytes)).Text);
    }
}

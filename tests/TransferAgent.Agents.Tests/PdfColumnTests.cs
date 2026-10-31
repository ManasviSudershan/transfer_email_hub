using TransferAgent.Agents.Documents;

namespace TransferAgent.Agents.Tests;

// Page columns versus table columns, on synthetic pages shaped like real transcripts.
public class PdfColumnTests
{
    private const double Size = 8;
    private const double Step = 11;

    private static List<string> Lines(byte[] pdf) =>
        PdfTextExtractor.Extract(pdf).Text.Split('\n').Select(l => l.Trim()).Where(l => l.Length > 0 && !l.StartsWith("---")).ToList();

    private static List<(double X, double Y, double Size, string Text)> Column(double x, double top, IEnumerable<string> lines)
    {
        var items = new List<(double, double, double, string)>();
        var y = top;
        foreach (var line in lines) { items.Add((x, y, Size, line)); y -= Step; }
        return items;
    }

    // A course row: code and title on the left, credits / grade / points as columns on the right of the same column.
    private static IEnumerable<(double X, double Y, double Size, string Text)> Row(double x, double y, string label, string credits, string grade, string points, double numbersAt) =>
        [(x, y, Size, label), (numbersAt, y, Size, credits), (numbersAt + 40, y, Size, grade), (numbersAt + 70, y, Size, points)];

    [Fact]
    public void Two_page_columns_are_read_one_after_the_other_with_the_title_kept_on_top()
    {
        var items = new List<(double X, double Y, double Size, string Text)> { (150, 560, 10, "Unofficial Transcript spanning both columns") };
        // different baselines on each side, as in real documents
        items.AddRange(Column(40, 520, Enumerable.Range(1, 14).Select(i => $"Left column sentence number {i} about the first term")));
        items.AddRange(Column(420, 515, Enumerable.Range(1, 14).Select(i => $"Right column sentence number {i} about the later term")));

        var lines = Lines(TestPdf.Build([[.. items]], 792, 612));

        Assert.Equal("Unofficial Transcript spanning both columns", lines[0]);
        Assert.Equal(Enumerable.Range(1, 14).Select(i => $"Left column sentence number {i} about the first term"), lines.Skip(1).Take(14));
        Assert.Equal(Enumerable.Range(1, 14).Select(i => $"Right column sentence number {i} about the later term"), lines.Skip(15).Take(14));
    }

    [Fact]
    public void A_footer_across_both_columns_stays_below_them()
    {
        var items = new List<(double X, double Y, double Size, string Text)>();
        items.AddRange(Column(40, 540, Enumerable.Range(1, 12).Select(i => $"Left column sentence number {i} about the first term")));
        items.AddRange(Column(420, 535, Enumerable.Range(1, 12).Select(i => $"Right column sentence number {i} about the later term")));
        items.Add((150, 360, 10, "End of the unofficial transcript across the whole page"));

        var lines = Lines(TestPdf.Build([[.. items]], 792, 612));

        Assert.Equal("End of the unofficial transcript across the whole page", lines[^1]);
        Assert.Equal("Left column sentence number 12 about the first term", lines[11]);
        Assert.Equal("Right column sentence number 1 about the later term", lines[12]);
    }

    [Fact]
    public void Columns_on_an_identical_line_grid_are_left_unsplit_but_reported()
    {
        // Indistinguishable from a table's label and value columns, so rows are never split; the extraction says so.
        var items = new List<(double X, double Y, double Size, string Text)>();
        items.AddRange(Column(40, 540, Enumerable.Range(1, 14).Select(i => $"Left column sentence number {i} about the first term")));
        items.AddRange(Column(420, 540, Enumerable.Range(1, 14).Select(i => $"Right column sentence number {i} about the later term")));

        var result = PdfTextExtractor.Extract(TestPdf.Build([[.. items]], 792, 612));

        Assert.Contains("number 1 about the first term   Right column sentence number 1", result.Text);
        Assert.Contains(result.Warnings, w => w.Contains("page 1") && w.Contains("columns"));
    }

    [Fact]
    public void A_plain_table_gives_no_column_warning()
    {
        var items = new List<(double X, double Y, double Size, string Text)>();
        for (var i = 0; i < 16; i++)
            items.AddRange(Row(40, 700 - i * Step, $"COURSE {100 + i} Introduction to Subject Number {i}", "4.00", "B+", "13.20", 430));
        Assert.Empty(PdfTextExtractor.Extract(TestPdf.Build([[.. items]])).Warnings);
    }

    [Fact]
    public void A_plain_table_is_never_split_even_though_its_columns_have_empty_strips_between_them()
    {
        // label column on the left, number columns far right: each row must stay on one line
        var items = new List<(double X, double Y, double Size, string Text)>();
        for (var i = 0; i < 16; i++)
            items.AddRange(Row(40, 700 - i * Step, $"COURSE {100 + i} Introduction to Subject Number {i}", "4.00", "B+", "13.20", 430));

        var lines = Lines(TestPdf.Build([[.. items]]));

        Assert.Equal(16, lines.Count);
        for (var i = 0; i < 16; i++)
        {
            Assert.StartsWith($"COURSE {100 + i}", lines[i]);
            Assert.EndsWith("4.00   B+   13.20", lines[i]);
        }
    }

    [Fact]
    public void Page_columns_that_each_hold_their_own_tables_keep_every_row_together()
    {
        // The shape of a two-column graduate transcript: terms flow down the left column then the right,
        // and each column has its own label | number columns.
        var items = new List<(double X, double Y, double Size, string Text)>();
        for (var i = 0; i < 12; i++)
            items.AddRange(Row(36, 540 - i * Step, $"LEFTCODE {5000 + i} Left Course Title {i}", "3.00", "A-", "11.100", 250));
        for (var i = 0; i < 10; i++)
            items.AddRange(Row(420, 535 - i * Step, $"RIGHTCODE {6000 + i} Right Course Title {i}", "3.00", "B", "9.000", 640));

        var lines = Lines(TestPdf.Build([[.. items]], 792, 612));

        Assert.Equal(22, lines.Count);
        for (var i = 0; i < 12; i++)
        {
            Assert.StartsWith($"LEFTCODE {5000 + i} Left Course Title {i}", lines[i]);
            Assert.EndsWith("3.00   A-   11.100", lines[i]);
        }
        for (var i = 0; i < 10; i++)
        {
            Assert.StartsWith($"RIGHTCODE {6000 + i} Right Course Title {i}", lines[12 + i]);
            Assert.EndsWith("3.00   B   9.000", lines[12 + i]);
        }
    }

    [Fact]
    public void A_small_page_with_a_gap_in_the_middle_is_not_treated_as_columns()
    {
        var items = new List<(double X, double Y, double Size, string Text)>();
        items.AddRange(Column(40, 700, ["Name   Jordan Lee", "Program   Computer Science", "Term   Fall 2025"]));
        items.AddRange(Column(400, 700, ["ID   12345", "Status   Active", "Standing   Good"]));

        var lines = Lines(TestPdf.Build([[.. items]]));

        Assert.Equal(3, lines.Count);
        Assert.Contains("Jordan Lee", lines[0]);
        Assert.Contains("12345", lines[0]);
    }
}

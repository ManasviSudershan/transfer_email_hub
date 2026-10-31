using System.Text;
using UglyToad.PdfPig;
using UglyToad.PdfPig.Content;

namespace TransferAgent.Agents.Documents;

public sealed record PdfExtraction(
    bool Success,
    string Text,
    int PageCount,
    int PagesRead,
    int CharCount,
    bool LooksScanned,
    string? Error,
    IReadOnlyList<string> Warnings)
{
    public static PdfExtraction Failed(string error) => new(false, "", 0, 0, 0, false, error, []);
}

// Text from a digital (not scanned) PDF, rebuilt line by line so that table rows stay on one line:
//   MATH 151   Calculus I      4.00   A-
// A page laid out in columns (terms flowing down the left column, then the right) is read one column at a time, with any
// line that spans both columns (a title, a footer) kept in its place.
// A scan has no text layer; it is reported as LooksScanned so a later step (vision, task 3.6) or a person can take over.
// The PDF is untrusted input: size and page limits apply, and any parser failure becomes a result, never an exception.
public static class PdfTextExtractor
{
    public const int MaxPages = 40;
    private const int MinCharsPerPage = 40;            // below this on average, the PDF is almost certainly an image
    private static readonly TimeSpan Timeout = TimeSpan.FromSeconds(30);

    // Two words closer than this (in line heights) are one phrase; further apart they are separate table columns.
    private const double ColumnGap = 1.5;

    // Page-column detection (FindGutter). A table's own columns also leave empty strips, so a strip only counts as a page
    // gutter when real text sits on both sides of it: a table's number columns are mostly numbers, a page column is mostly words.
    private const int MaxColumnDepth = 2;               // at most three columns
    private const int MinWordsForColumns = 40;
    private const double MinGutterInLineHeights = 1.5;  // and at least 8 points
    private const double MaxCrossingLines = 0.12;       // share of lines allowed to run across the gutter (titles, footers)
    private const double MinSideShare = 0.2;            // each side must hold this share of all words
    private const double MinTextyShare = 0.3;           // ...and this share of them must be real words, not numbers or grades
    private const int MinLinesPerSide = 6;              // a handful of lines is a small table, not a page column
    private const double MaxPairedShare = 0.8;          // in a table, nearly every line on one side shares its baseline with a line on the other
    private const double MaxNumericShare = 0.45;        // a side that is mostly numbers is a table's number columns, not a page column
    private const double MinWordsPerLineForWarning = 5; // only a page of running text (not a table's short cells) justifies the "columns" warning

    public static async Task<PdfExtraction> ExtractAsync(byte[] pdf, CancellationToken ct = default)
    {
        try
        {
            return await Task.Run(() => Extract(pdf), ct).WaitAsync(Timeout, ct);
        }
        catch (TimeoutException)
        {
            return PdfExtraction.Failed($"reading the PDF took longer than {Timeout.TotalSeconds:0} seconds");
        }
    }

    public static PdfExtraction Extract(byte[] pdf)
    {
        if (pdf.Length == 0) return PdfExtraction.Failed("the file is empty");
        try
        {
            using var document = PdfDocument.Open(pdf);
            var warnings = new List<string>();
            var pageCount = document.NumberOfPages;
            var toRead = Math.Min(pageCount, MaxPages);
            if (pageCount > MaxPages) warnings.Add($"the PDF has {pageCount} pages; only the first {MaxPages} were read");

            var text = new StringBuilder();
            var chars = 0;
            for (var n = 1; n <= toRead; n++)
            {
                var (lines, ambiguousColumns) = PageLines(document.GetPage(n));
                if (ambiguousColumns)
                    warnings.Add($"page {n} may have text in columns that could not be separated safely, so lines from different columns can be mixed");
                chars += lines.Sum(l => l.Count(c => !char.IsWhiteSpace(c)));
                text.Append("--- page ").Append(n).Append(" of ").Append(pageCount).AppendLine(" ---");
                foreach (var line in lines) text.AppendLine(line);
            }

            var scanned = toRead == 0 || chars / (double)toRead < MinCharsPerPage;
            if (scanned) warnings.Add("the PDF has little or no text layer; it is probably a scan or an image");
            return new PdfExtraction(true, text.ToString().TrimEnd(), pageCount, toRead, chars, scanned, null, warnings);
        }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            // Encrypted, truncated, or not a PDF at all.
            return PdfExtraction.Failed($"could not read the PDF ({ex.GetType().Name}: {ex.Message})");
        }
    }

    private static (List<string> Lines, bool AmbiguousColumns) PageLines(Page page)
    {
        var words = page.GetWords().Where(w => !string.IsNullOrWhiteSpace(w.Text)).ToList();
        var lines = Layout(words, 0);
        // Nothing was split, yet a strip exists that would be a page gutter if the two sides did not line up row for row.
        var ambiguous = FindGutter(words) is null && words.Count >= MinWordsForColumns && LooksLikeColumnsOnAlignedRows(words);
        return (lines, ambiguous);
    }

    // Reads a region top to bottom. If it holds page columns, they are read one after the other; each column may itself be split.
    private static List<string> Layout(List<Word> words, int depth)
    {
        if (words.Count == 0) return [];
        var gutter = depth < MaxColumnDepth ? FindGutter(words) : null;
        if (gutter is null) return Cluster(words).Select(Join).Where(l => l.Length > 0).ToList();

        var result = new List<string>();
        var run = new List<Word>();   // consecutive lines that do not run across the gutter

        void FlushColumns()
        {
            if (run.Count == 0) return;
            result.AddRange(Layout(run.Where(w => Centre(w) < gutter.Value.Middle).ToList(), depth + 1));
            result.AddRange(Layout(run.Where(w => Centre(w) >= gutter.Value.Middle).ToList(), depth + 1));
            run.Clear();
        }

        foreach (var line in Cluster(words))
        {
            if (line.Any(w => Crosses(w, gutter.Value)))
            {
                FlushColumns();                       // a title or footer across both columns stays between them
                result.Add(Join(line));
            }
            else run.AddRange(line);
        }
        FlushColumns();
        return result.Where(l => l.Length > 0).ToList();
    }

    private readonly record struct Gutter(double Left, double Right)
    {
        public double Middle => (Left + Right) / 2;
    }

    private static Gutter? FindGutter(List<Word> words)
    {
        if (words.Count < MinWordsForColumns) return null;
        var minWidth = Math.Max(8, MedianHeight(words) * MinGutterInLineHeights);

        // Several strips can qualify (a page gutter, and gaps between a column's own table columns): take the one that
        // looks most like two independent columns, i.e. whose two sides share the fewest baselines.
        Gutter? best = null;
        var bestScore = double.MaxValue;
        foreach (var candidate in Strips(words, minWidth))
            if (ColumnScore(words, candidate) is { } score && score < bestScore)
            {
                best = candidate;
                bestScore = score;
            }
        return best;
    }

    private static double MedianHeight(List<Word> words) => words.Select(Height).OrderBy(h => h).ElementAt(words.Count / 2);

    // Vertical strips in the middle 60% of the text that almost no line crosses and that are at least minWidth wide.
    private static IEnumerable<Gutter> Strips(List<Word> words, double minWidth)
    {
        var lines = Cluster(words);
        var minX = words.Min(w => w.BoundingBox.Left);
        var maxX = words.Max(w => w.BoundingBox.Right);
        var span = maxX - minX;
        if (span < minWidth * 6) yield break;

        // How many lines have a word over each x position (1-point steps).
        var from = (int)Math.Floor(minX + span * 0.2);
        var to = (int)Math.Ceiling(maxX - span * 0.2);
        var cover = new int[to - from + 1];
        foreach (var line in lines)
        {
            var seen = new bool[cover.Length];
            foreach (var w in line)
                for (var x = Math.Max(from, (int)w.BoundingBox.Left); x <= Math.Min(to, (int)Math.Ceiling(w.BoundingBox.Right)); x++) seen[x - from] = true;
            for (var i = 0; i < cover.Length; i++) if (seen[i]) cover[i]++;
        }

        var maxCrossing = Math.Max(2, (int)Math.Floor(lines.Count * MaxCrossingLines));
        for (var i = 0; i < cover.Length;)
        {
            if (cover[i] > maxCrossing) { i++; continue; }
            var start = i;
            while (i < cover.Length && cover[i] <= maxCrossing) i++;
            if (i - start >= minWidth) yield return new Gutter(from + start, from + i);
        }
    }

    // Null if the strip cannot be a page gutter. Otherwise how much its two sides look like the halves of the same rows (0 = independent
    // columns, 1 = a table's label column and number column). A page gutter has real text on both sides, enough lines on each, and
    // sides that are not mostly numbers.
    private static double? ColumnScore(List<Word> words, Gutter gutter)
    {
        var left = words.Where(w => Centre(w) < gutter.Middle && !Crosses(w, gutter)).ToList();
        var right = words.Where(w => Centre(w) >= gutter.Middle && !Crosses(w, gutter)).ToList();
        var sides = new[] { left, right };
        if (!sides.All(s => s.Count >= words.Count * MinSideShare && s.Count(IsTexty) >= s.Count * MinTextyShare)) return null;
        if (!sides.All(s => s.Count(IsNumber) <= s.Count * MaxNumericShare)) return null;

        var leftLines = Cluster(left);
        var rightLines = Cluster(right);
        if (leftLines.Count < MinLinesPerSide || rightLines.Count < MinLinesPerSide) return null;
        var paired = Math.Max(PairedShare(leftLines, rightLines), PairedShare(rightLines, leftLines));
        return paired <= MaxPairedShare ? paired : null;
    }

    // True when some strip passes every column test except the baseline-pairing one: two columns on an identical line grid look
    // exactly like a table's label and value columns, so they are left unsplit (never risk breaking table rows) but reported.
    private static bool LooksLikeColumnsOnAlignedRows(List<Word> words)
    {
        var minWidth = Math.Max(8, MedianHeight(words) * MinGutterInLineHeights);
        return Strips(words, minWidth).Any(g =>
        {
            var left = words.Where(w => Centre(w) < g.Middle && !Crosses(w, g)).ToList();
            var right = words.Where(w => Centre(w) >= g.Middle && !Crosses(w, g)).ToList();
            var sides = new[] { left, right };
            return sides.All(x => x.Count >= words.Count * MinSideShare && x.Count(IsTexty) >= x.Count * MinTextyShare
                                  && x.Count(IsNumber) <= x.Count * MaxNumericShare)
                   && Cluster(left).Count >= MinLinesPerSide && Cluster(right).Count >= MinLinesPerSide
                   && left.Count / (double)Cluster(left).Count >= MinWordsPerLineForWarning
                   && right.Count / (double)Cluster(right).Count >= MinWordsPerLineForWarning
                   && ColumnScore(words, g) is null;
        });
    }

    // The share of lines in `lines` that have a line at the same height in `others`.
    private static double PairedShare(List<List<Word>> lines, List<List<Word>> others)
    {
        var paired = lines.Count(l => others.Any(o => Math.Abs(Baseline(o[0]) - Baseline(l[0])) <= Math.Max(1.5, Height(l[0]) * 0.4)));
        return paired / (double)lines.Count;
    }

    // A real word, as opposed to a number, a grade or a code fragment.
    private static bool IsTexty(Word w) => w.Text.Count(char.IsLetter) >= 3;

    private static bool IsNumber(Word w) =>
        decimal.TryParse(w.Text.Trim('.', ',', '%'), System.Globalization.NumberStyles.Number, System.Globalization.CultureInfo.InvariantCulture, out _);

    private static bool Crosses(Word w, Gutter g) => w.BoundingBox.Left < g.Right && w.BoundingBox.Right > g.Left;

    private static double Centre(Word w) => (w.BoundingBox.Left + w.BoundingBox.Right) / 2;

    // Groups words into lines by baseline, top of the page first (PDF y grows upwards).
    private static List<List<Word>> Cluster(List<Word> words)
    {
        var ordered = words.OrderByDescending(Baseline).ThenBy(w => w.BoundingBox.Left).ToList();
        var lines = new List<List<Word>>();
        foreach (var word in ordered)
        {
            var current = lines.LastOrDefault();
            var tolerance = Math.Max(1.5, Height(word) * 0.4);
            if (current is not null && Math.Abs(Baseline(current[0]) - Baseline(word)) <= tolerance) current.Add(word);
            else lines.Add([word]);
        }
        return lines;
    }

    private static string Join(List<Word> line)
    {
        var sorted = line.OrderBy(w => w.BoundingBox.Left).ToList();
        var sb = new StringBuilder(sorted[0].Text);
        for (var i = 1; i < sorted.Count; i++)
        {
            var gap = sorted[i].BoundingBox.Left - sorted[i - 1].BoundingBox.Right;
            var height = Math.Max(1, Math.Max(Height(sorted[i]), Height(sorted[i - 1])));
            sb.Append(gap > height * ColumnGap ? "   " : " ").Append(sorted[i].Text);
        }
        return sb.ToString().Trim();
    }

    private static double Baseline(Word w) => Math.Round(w.Letters[0].StartBaseLine.Y, 1);

    private static double Height(Word w) => w.Letters.Max(l => l.FontSize);
}

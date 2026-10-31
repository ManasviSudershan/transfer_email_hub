using System.Globalization;
using System.Text;

namespace TransferAgent.Core.Parsing;

public enum FlagSeverity { Info, Review }

// Scope is "document" or "course 3" (1-based); Field is the thing that is doubtful.
public sealed record ParseFlag(string Scope, int? CourseIndex, string Field, string Reason, FlagSeverity Severity, string? Value);

public sealed record ParseReport(IReadOnlyList<ParseFlag> Flags)
{
    // Any Review flag sends the case to a person (rule R8). Info flags are only recorded.
    public bool NeedsReview => Flags.Any(f => f.Severity == FlagSeverity.Review);
    public IEnumerable<ParseFlag> ReviewFlags => Flags.Where(f => f.Severity == FlagSeverity.Review);
}

// The model's own confidence is only one signal and a poorly calibrated one. This checks every extracted value against the
// text the model was given: a value that is not in the document (invented, or smuggled in by an injected instruction that is
// not on the page) is flagged, however confident the model was. Pure code, no AI.
public static class ParseValidator
{
    public const double DefaultThreshold = 0.8;
    // Credit systems differ (US 3-5, UK module 10-30, ECTS 3-30), so the bound is generous and relative to the document's own courses.
    public const decimal MaxPlausibleCredits = 60m;
    public const decimal MaxTimesTheMedian = 5m;

    private static readonly System.Text.RegularExpressions.Regex GradeShape = new(@"^[\p{L}0-9+\-./,% ]{1,15}$", System.Text.RegularExpressions.RegexOptions.Compiled);

    public static ParseReport Validate(ParsedTranscript t, string sourceText, double threshold = DefaultThreshold)
    {
        var flags = new List<ParseFlag>();
        var text = new SourceText(sourceText);

        void Doc(string field, string reason, FlagSeverity severity, string? value = null) =>
            flags.Add(new("document", null, field, reason, severity, value));

        if (!t.DocumentType.Equals("transcript", StringComparison.OrdinalIgnoreCase))
            Doc("document_type", $"the document looks like a {t.DocumentType}, not a transcript", FlagSeverity.Review, t.DocumentType);
        else if (t.DocumentTypeConfidence < threshold)
            Doc("document_type", $"confidence {t.DocumentTypeConfidence:0.00} that this is a transcript is below {threshold:0.00}", FlagSeverity.Review);

        CheckText("institution", t.Institution, t.InstitutionConfidence, text.Contains, Doc, threshold, required: true);
        CheckText("student_name", t.StudentName, t.StudentNameConfidence, text.ContainsAllWords, Doc, threshold, required: true);
        if (t.Calendar.Equals("unknown", StringComparison.OrdinalIgnoreCase))
            Doc("calendar", "the document does not say whether credits are semester or quarter", FlagSeverity.Info);
        else if (t.CalendarConfidence < threshold)
            Doc("calendar", $"confidence {t.CalendarConfidence:0.00} in the calendar type is below {threshold:0.00}", FlagSeverity.Review, t.Calendar);

        if (t.Courses.Count == 0) Doc("courses", "no courses were found", FlagSeverity.Review);

        var positive = t.Courses.Where(c => c.Credits > 0).Select(c => c.Credits!.Value).OrderBy(x => x).ToList();
        decimal? median = positive.Count >= 4 ? positive[positive.Count / 2] : null;

        for (var i = 0; i < t.Courses.Count; i++)
        {
            var c = t.Courses[i];
            var n = i + 1;
            void Course(string field, string reason, FlagSeverity severity, string? value = null) =>
                flags.Add(new($"course {n}", n, field, reason, severity, value));

            // The row the title sits on. Grade and credits must be on that row: "B+" printed in the grading key does not
            // make "B+" a correct grade for this course. A title that wraps over several lines falls back to the whole document.
            // The same course can be printed in two terms (a retake, an unfinished thesis), so every line that holds the title is a candidate row.
            var rows = string.IsNullOrWhiteSpace(c.Title) ? [] : text.Rows(c.Title);
            var row = rows.Count == 0 ? null : rows[0];
            bool OnARow(Func<string[], bool> test) => rows.Any(test);

            CheckText("code", c.Code, c.Confidence.Code, text.ContainsCode, Course, threshold, required: true);
            CheckText("title", c.Title, c.Confidence.Title, v => text.Contains(v) || text.ContainsWrapped(v), Course, threshold, required: true);
            CheckText("grade", c.Grade, c.Confidence.Grade, v => row is null ? text.ContainsToken(v) : OnARow(r => SourceText.RowHasToken(r, v)), Course, threshold, required: false);
            CheckText("term", c.Term, c.Confidence.Term, text.Contains, Course, threshold, required: false);
            // Letters, digits and + - . , % / cover letter, percentage, 10-point and pass/fail scales. A "?" or other symbol means a smudged or garbled grade.
            if (!string.IsNullOrWhiteSpace(c.Grade) && !GradeShape.IsMatch(c.Grade.Trim()))
                Course("grade", "the grade contains characters that are not part of any grading scale (smudged or garbled?)", FlagSeverity.Review, c.Grade);

            if (!string.IsNullOrWhiteSpace(c.Result) && c.Result.Trim().ToLowerInvariant() is not ("repeated" or "excluded") && row is not null && !OnARow(r => SourceText.RowHasToken(r, c.Result)))
                Course("result", "this result word is not on the same row as the course title", FlagSeverity.Review, c.Result);
            if (c.CreditsEarned is { } earned && row is not null && !OnARow(r => SourceText.RowHasNumber(r, earned)))
                Course("credits_earned", "this number is not on the same row as the course title", FlagSeverity.Review, earned.ToString(CultureInfo.InvariantCulture));
            if (c.Credits is null) Course("credits", "not found on the document", FlagSeverity.Review);
            else
            {
                if (c.Credits <= 0 || c.Credits > MaxPlausibleCredits)
                    Course("credits", $"{c.Credits} credits is outside the plausible range (0 to {MaxPlausibleCredits})", FlagSeverity.Review, c.Credits.ToString());
                else if (median is { } m && c.Credits > m * MaxTimesTheMedian)
                    Course("credits", $"{c.Credits} credits is more than {MaxTimesTheMedian}x the typical {m} on this document", FlagSeverity.Review, c.Credits.ToString());
                else if (!(row is null ? text.ContainsNumber(c.Credits.Value) : OnARow(r => SourceText.RowHasNumber(r, c.Credits.Value))))
                    Course("credits", row is null ? "this number does not appear in the document" : "this number is not on the same row as the course title",
                        FlagSeverity.Review, c.Credits.ToString());
                if (c.Confidence.Credits < threshold)
                    Course("credits", $"model confidence {c.Confidence.Credits:0.00} is below {threshold:0.00}", FlagSeverity.Review, c.Credits.ToString());
            }
        }

        CheckTotals(t, sourceText, flags);

        // The same code in the same term twice is odd but possible (a repeated row, or a genuine retake): record it, do not block.
        foreach (var dup in t.Courses.Select((c, i) => (c, n: i + 1)).Where(x => x.c.Code is not null)
                     .GroupBy(x => (Code: SourceText.Normalize(x.c.Code!), Term: SourceText.Normalize(x.c.Term ?? "")))
                     .Where(g => g.Count() > 1))
            flags.Add(new("document", null, "courses", $"{dup.Key.Code} appears {dup.Count()} times in the same term (rows {string.Join(", ", dup.Select(x => x.n))})", FlagSeverity.Info, null));

        return new ParseReport(flags);
    }

    private static readonly HashSet<string> TransferGrades = new(StringComparer.OrdinalIgnoreCase) { "T", "TR", "TC", "TRF", "EX", "CR", "AP" };

    private static readonly System.Text.RegularExpressions.Regex Attempted =
        new(@"attempted\s*[:=]?\s*(\d+(?:\.\d+)?)", System.Text.RegularExpressions.RegexOptions.IgnoreCase | System.Text.RegularExpressions.RegexOptions.Compiled);

    // The credits we extracted must add up to what the document says it attempted ("Term: Attempted 12.00", "Cumulative ... Attempted 20.00").
    // A wrong column (grade points read as credits), a dropped row or a swapped number all break the sum. Only runs when the document
    // prints such totals; a sum that matches the largest total (a cumulative line) or the term lines passes.
    private static void CheckTotals(ParsedTranscript t, string sourceText, List<ParseFlag> flags)
    {
        var printed = Attempted.Matches(sourceText)
            .Select(m => decimal.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture)).ToList();
        if (printed.Count == 0 || t.Courses.Count == 0) return;

        // Courses marked as transfer or exam credit were taken elsewhere, so a document's own "Attempted" total usually leaves them out.
        static bool Transferred(ParsedCourse c) => c.Source is "transfer" or "exam" || c.Grade is not null && TransferGrades.Contains(c.Grade.Trim().ToUpperInvariant());
        var withTransfer = t.Courses.Where(c => c.Credits is not null).Sum(c => c.Credits!.Value);
        var withoutTransfer = t.Courses.Where(c => c.Credits is not null && !Transferred(c)).Sum(c => c.Credits!.Value);
        var max = printed.Max();
        bool Adds(decimal sum) => sum == max || sum == printed.Sum() - max || sum == printed.Sum();
        var matches = Adds(withTransfer) || Adds(withoutTransfer);
        var extracted = withoutTransfer != withTransfer && Adds(withoutTransfer) ? withoutTransfer : withTransfer;
        if (!matches)
            flags.Add(new("document", null, "credit_totals",
                $"the extracted credits add up to {extracted}, but the document's own totals say {string.Join(" / ", printed.Distinct())}",
                FlagSeverity.Review, extracted.ToString(CultureInfo.InvariantCulture)));
    }

    private static void CheckText(string field, string? value, double confidence, Func<string, bool> inSource,
        Action<string, string, FlagSeverity, string?> flag, double threshold, bool required)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            flag(field, "not found on the document", required ? FlagSeverity.Review : FlagSeverity.Info, null);
            return;
        }
        if (!inSource(value)) flag(field, "this text does not appear in the document", FlagSeverity.Review, value);
        if (confidence < threshold) flag(field, $"model confidence {confidence:0.00} is below {threshold:0.00}", FlagSeverity.Review, value);
    }

    // The document text, normalised once, with the lookups the checks need.
    private sealed class SourceText
    {
        private readonly string _flat;
        private readonly List<string[]> _lines;
        private readonly List<(string Flat, string[] Tokens)> _rows;
        private readonly HashSet<string> _tokens;
        private readonly HashSet<string> _words;
        private readonly List<decimal> _numbers = [];

        public SourceText(string raw)
        {
            _flat = Normalize(raw);
            _lines = raw.Split('\n').Select(l => Tokens(l)).Where(t => t.Length > 0).ToList();
            _rows = _lines.Select(l => (Normalize(string.Join(' ', l)), l.Select(Normalize).ToArray())).ToList();
            _tokens = _lines.SelectMany(l => l).Select(Normalize).ToHashSet(StringComparer.Ordinal);
            _words = _tokens.Select(w => w.Trim('.', ',', ';', ':', '(', ')')).ToHashSet(StringComparer.Ordinal);
            foreach (var token in _tokens)
                if (decimal.TryParse(token.Trim('.', ',', ';', ':', '(', ')'), NumberStyles.Number, CultureInfo.InvariantCulture, out var d)) _numbers.Add(d);
        }

        public bool Contains(string value) => _flat.Contains(Normalize(value), StringComparison.Ordinal);

        // "Lee, Jordan A." is grounded when every word of it is in the text, in any order (names are printed in either order).
        public bool ContainsAllWords(string value) =>
            Tokens(value).Select(w => w.Trim('.', ',')).Where(w => w.Length > 0).All(w => _flat.Contains(Normalize(w), StringComparison.Ordinal));

        // Some documents print "CS 12" as two columns ("CS   12"), so the parts only need to follow each other on one line.
        public bool ContainsCode(string value)
        {
            var parts = Tokens(value);
            return parts.Length > 0 && _lines.Any(line => InOrder(line, parts));
        }

        // A title can be split by the layout: wrapped over two or three lines, with the grade and credits of its row in between, or columns read in another
        // order. It is grounded when each of its words is a whole word somewhere in the document (word by word, so an invented word is still caught).
        public bool ContainsWrapped(string value)
        {
            var words = Tokens(value).Select(w => Normalize(w).Trim('.', ',', ';', ':', '(', ')')).Where(w => w.Length > 0 && w.Any(char.IsLetterOrDigit)).ToArray();
            return words.Length >= 2 && words.All(_words.Contains);
        }

        public bool ContainsToken(string value) => _tokens.Contains(Normalize(value));

        // The tokens of every line that holds the anchor text (a course title); empty when no single line does.
        public List<string[]> Rows(string anchor)
        {
            var needle = Normalize(anchor);
            return _rows.Where(r => r.Flat.Contains(needle, StringComparison.Ordinal)).Select(r => r.Tokens).ToList();
        }

        public static bool RowHasToken(string[] row, string value) => row.Contains(Normalize(value));

        public static bool RowHasNumber(string[] row, decimal value) =>
            row.Any(t => decimal.TryParse(t.Trim('.', ',', ';', ':', '(', ')'), NumberStyles.Number, CultureInfo.InvariantCulture, out var d) && d == value);

        public bool ContainsNumber(decimal value) => _numbers.Contains(value);

        private static bool InOrder(string[] line, string[] parts)
        {
            var at = -1;
            foreach (var part in parts)
            {
                var found = Array.FindIndex(line, at + 1, t => t.Equals(part, StringComparison.OrdinalIgnoreCase));
                if (found < 0) return false;
                at = found;
            }
            return true;
        }

        private static string[] Tokens(string s) => s.Split([' ', '\t', '\r'], StringSplitOptions.RemoveEmptyEntries);

        public static string Normalize(string s)
        {
            s = s.Normalize(NormalizationForm.FormKC);
            var sb = new StringBuilder(s.Length);
            var space = false;
            foreach (var ch in s)
            {
                var c = ch switch { ' ' => ' ', '–' or '—' or '−' => '-', '‘' or '’' => '\'', '“' or '”' => '"', _ => ch };
                if (char.IsWhiteSpace(c)) { space = true; continue; }
                if (space && sb.Length > 0) sb.Append(' ');
                space = false;
                sb.Append(char.ToLowerInvariant(c));
            }
            return sb.ToString();
        }
    }
}

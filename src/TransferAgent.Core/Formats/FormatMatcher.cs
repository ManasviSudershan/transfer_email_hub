using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace TransferAgent.Core.Formats;

public sealed record SanitizedSignature(FormatSignature? Signature, IReadOnlyList<string> Issues);

// Pure code: fingerprinting, cleaning what the model reports about a template, and recognising a known format in new text.
public static class FormatMatcher
{
    public const int MaxHeaders = 15;
    public const int MinHeaders = 3;
    public const int MaxLabelLength = 40;
    public const int MaxFreeTextLength = 120;
    public const double MinHeaderMatch = 0.8;

    // Letters, digits, spaces and light punctuation only. No quotes, brackets, angle brackets or braces: a stored label is later shown
    // to the model as a hint, so it must not be able to look like markup or like a delimiter.
    private static readonly Regex Allowed = new(@"^[\p{L}\p{N} .#%/&()\-:,]+$", RegexOptions.Compiled);

    public static string Normalize(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return "";
        var sb = new StringBuilder(s.Length);
        var space = false;
        foreach (var ch in s)
        {
            var c = ch switch { ' ' => ' ', '–' or '—' or '−' => '-', _ => ch };
            if (char.IsWhiteSpace(c)) { space = true; continue; }
            if (space && sb.Length > 0) sb.Append(' ');
            space = false;
            sb.Append(char.ToLowerInvariant(c));
        }
        return sb.ToString();
    }

    // The same template gives the same fingerprint whatever the student, the case of the letters or the order of the headings.
    public static string Fingerprint(string institution, FormatSignature s)
    {
        var parts = new[] { Normalize(institution), string.Join("|", s.ColumnHeaders.Select(Normalize).OrderBy(h => h, StringComparer.Ordinal)), Normalize(s.CreditLabel) };
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(string.Join("\n", parts)))).ToLowerInvariant();
    }

    // What the model said about the template, reduced to what is safe and true: every heading and label must really be printed in the
    // document, be short and plain, and a signature with too few headings is not a template at all.
    public static SanitizedSignature Sanitize(FormatSignature? raw, string institution, string documentText)
    {
        var issues = new List<string>();
        if (raw is null) return new(null, ["the model returned no format description"]);

        var text = Normalize(documentText);
        if (string.IsNullOrWhiteSpace(institution) || !text.Contains(Normalize(institution), StringComparison.Ordinal))
            return new(null, ["the institution name does not appear in the document"]);

        var headers = new List<string>();
        foreach (var h in raw.ColumnHeaders.Select(x => x?.Trim() ?? "").Where(x => x.Length > 0))
        {
            if (headers.Count >= MaxHeaders) { issues.Add($"more than {MaxHeaders} headings; the rest were ignored"); break; }
            if (!Plain(h, MaxLabelLength)) { issues.Add($"heading \"{Clip(h)}\" was dropped (too long or has unusual characters)"); continue; }
            if (!text.Contains(Normalize(h), StringComparison.Ordinal)) { issues.Add($"heading \"{h}\" was dropped (not printed in the document)"); continue; }
            if (headers.Any(x => Normalize(x) == Normalize(h))) continue;
            headers.Add(h);
        }
        if (headers.Count < MinHeaders) { issues.Add($"only {headers.Count} usable headings; at least {MinHeaders} are needed to recognise a template"); return new(null, issues); }

        string? Grounded(string? value, string what)
        {
            if (string.IsNullOrWhiteSpace(value)) return null;
            if (!Plain(value.Trim(), MaxLabelLength)) { issues.Add($"{what} was dropped (too long or has unusual characters)"); return null; }
            if (!text.Contains(Normalize(value), StringComparison.Ordinal)) { issues.Add($"{what} \"{value}\" was dropped (not printed in the document)"); return null; }
            return value.Trim();
        }
        string? Described(string? value, string what, int max)
        {
            if (string.IsNullOrWhiteSpace(value)) return null;
            if (!Plain(value.Trim(), max)) { issues.Add($"{what} was dropped (too long or has unusual characters)"); return null; }
            return value.Trim();
        }

        var signature = new FormatSignature(
            headers,
            Grounded(raw.CreditLabel, "credit label"),
            Grounded(raw.TermStyle, "term example"),
            Described(raw.GradeStyle, "grade style", MaxFreeTextLength),
            Math.Clamp(raw.PageColumns, 1, 3),
            raw.MultiPage,
            Described(raw.Notes, "notes", MaxFreeTextLength));
        return new(signature, issues);
    }

    // A format is recognised when its institution name is printed in the text and at least 80% of its headings are too.
    // The best match wins; no match means a new format.
    public static StoredFormat? Match(IEnumerable<StoredFormat> known, string documentText)
    {
        var text = Normalize(documentText);
        StoredFormat? best = null;
        var bestScore = 0.0;
        foreach (var f in known.Where(f => f.Status != FormatStatus.Retired))
        {
            if (!text.Contains(Normalize(f.InstitutionName), StringComparison.Ordinal)) continue;
            var headers = f.Signature.ColumnHeaders;
            if (headers.Count < MinHeaders) continue;
            var share = headers.Count(h => text.Contains(Normalize(h), StringComparison.Ordinal)) / (double)headers.Count;
            if (share < MinHeaderMatch) continue;
            var score = share + headers.Count / 1000.0; // among equals, the more detailed template wins
            if (score > bestScore) { best = f; bestScore = score; }
        }
        return best;
    }

    public static FormatHints? ToHints(StoredFormat? f) => f is null ? null : new FormatHints(
        f.InstitutionName, f.Verified ? f.Calendar : null, f.Signature.ColumnHeaders, f.Signature.CreditLabel, f.Signature.TermStyle, f.Signature.GradeStyle, f.Signature.Notes);

    // The calendar to use for credit conversion: what the document itself says wins; a remembered calendar fills in only when the
    // document is silent AND staff have verified that format. An unverified guess must never decide whether credits are converted.
    public static string EffectiveCalendar(string parsedCalendar, StoredFormat? matched) =>
        !parsedCalendar.Equals("unknown", StringComparison.OrdinalIgnoreCase) ? parsedCalendar
        : matched is { Verified: true, Calendar: { Length: > 0 } c } ? c
        : "unknown";

    private static bool Plain(string s, int max) => s.Length <= max && Allowed.IsMatch(s);

    private static string Clip(string s) => s.Length <= 30 ? s : s[..30] + "...";
}

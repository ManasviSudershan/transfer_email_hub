using System.Text;
using System.Text.RegularExpressions;

namespace TransferAgent.Core.Matching;

// The part of a syllabus that says what the course IS: description, learning outcomes and the weekly topics. Used to search and to compare.
// BU syllabi are numbered ("3. COURSE DESCRIPTION", "4. LEARNING OUTCOMES", "10. TENTATIVE WEEKLY SCHEDULE"); a syllabus without such headings
// (a student's, from any school) falls back to its first part.
public static partial class SyllabusSections
{
    public const int DigestChars = 3600;

    private static readonly string[] Wanted = ["DESCRIPTION", "OUTCOMES", "WEEKLY SCHEDULE", "SCHEDULE", "TOPICS", "LABORATORY"];

    public static IReadOnlyDictionary<string, string> Split(string text)
    {
        var sections = new Dictionary<string, string>();
        var heading = (string?)null;
        var body = new StringBuilder();
        void Flush() { if (heading is not null && !sections.ContainsKey(heading)) sections[heading] = body.ToString().Trim(); body.Clear(); }
        foreach (var raw in text.Replace("\r", "").Split('\n'))
        {
            var line = raw.Trim();
            if (line.StartsWith("--- page ")) continue;
            var m = Heading().Match(line);
            if (m.Success) { Flush(); heading = m.Groups[1].Value.Trim().ToUpperInvariant(); continue; }
            if (heading is not null) body.AppendLine(line);
        }
        Flush();
        return sections;
    }

    // title line + the wanted sections, cut to a size a model can compare five of at once
    public static string Digest(string text, string? title = null, int maxChars = DigestChars)
    {
        var sections = Split(text);
        var picked = sections.Where(s => Wanted.Any(w => s.Key.Contains(w)) && !s.Key.Contains("HUB")).ToList();
        var sb = new StringBuilder();
        if (!string.IsNullOrWhiteSpace(title)) sb.AppendLine(title);
        if (picked.Count == 0) sb.Append(text.Length > maxChars ? text[..maxChars] : text);
        else
        {
            var per = Math.Max(500, maxChars / picked.Count);
            foreach (var (name, body) in picked)
            {
                sb.AppendLine($"[{name}]");
                var clean = Whitespace().Replace(body, " ").Trim();
                sb.AppendLine(clean.Length > per ? clean[..per] : clean);
            }
        }
        var result = sb.ToString().Trim();
        return result.Length > maxChars + 200 ? result[..(maxChars + 200)] : result;
    }

    [GeneratedRegex(@"^\d{1,2}\.\s+([A-Z][A-Z &/,\-]{3,})$")] private static partial Regex Heading();
    [GeneratedRegex(@"\s+")] private static partial Regex Whitespace();
}

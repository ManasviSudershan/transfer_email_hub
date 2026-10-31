using System.Text.RegularExpressions;

namespace TransferAgent.Core.Equivalency;

// What the loader of the simulated BU syllabus store (task 1.10) reads from a file name and from the top of a BU syllabus PDF.
// BU file names look like CAS_CS_112_Syllabus.pdf (college, department, number) and the first page like:
//   CAS CS 112: Introduction to Computer Science 2
//   Course Syllabus  Fall 2026  4 Units
//   Version 1.0 - sample syllabus with synthetic data
public sealed record BuSyllabusHeader(string? Code, string? Title, string? Term, decimal? Units, string? Version);

public static partial class BuSyllabusInfo
{
    // "CAS_CS_112_Syllabus.pdf" -> "CAS CS 112"; null when the name does not follow the pattern.
    public static string? CodeFromFileName(string fileName)
    {
        var m = FileName().Match(Path.GetFileNameWithoutExtension(fileName.Trim()));
        return m.Success ? $"{m.Groups[1].Value.ToUpperInvariant()} {m.Groups[2].Value.ToUpperInvariant()} {m.Groups[3].Value}" : null;
    }

    public static BuSyllabusHeader ParseHeader(string text)
    {
        var head = text.Length > 3000 ? text[..3000] : text;
        var code = TitleLine().Match(head);
        var info = TermLine().Match(head);
        var version = VersionLine().Match(head);
        return new(
            code.Success ? CourseCode.Normalise(code.Groups[1].Value) : null,
            code.Success ? code.Groups[2].Value.Trim() : null,
            info.Success ? Tidy(info.Groups[1].Value) : null,
            info.Success && decimal.TryParse(info.Groups[2].Value, System.Globalization.NumberStyles.Number, System.Globalization.CultureInfo.InvariantCulture, out var u) ? u : null,
            version.Success ? version.Groups[1].Value : null);
    }

    // the separators between the words of the header line (bullets, bars, dashes) are not part of the term
    private static string? Tidy(string s) => TrimSeparators().Replace(s, "") is { Length: > 0 } t ? t : null;

    [GeneratedRegex(@"^[\W_]+|[\W_]+$")] private static partial Regex TrimSeparators();
    [GeneratedRegex(@"^([A-Za-z]{2,4})[_\- ]([A-Za-z]{2,5})[_\- ](\d{2,4}[A-Za-z]?)(?:[_\- ].*)?$")] private static partial Regex FileName();
    [GeneratedRegex(@"^\s*([A-Z]{2,4}\s+[A-Z]{2,5}\s+\d{2,4}[A-Z]?)\s*:\s*(.+?)\s*$", RegexOptions.Multiline)] private static partial Regex TitleLine();
    [GeneratedRegex(@"Course Syllabus\s+(.+?)\s+(\d+(?:\.\d+)?)\s+Units?", RegexOptions.IgnoreCase)] private static partial Regex TermLine();
    [GeneratedRegex(@"Version\s+(\d+(?:\.\d+)*)", RegexOptions.IgnoreCase)] private static partial Regex VersionLine();
}

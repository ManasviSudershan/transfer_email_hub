using System.Globalization;
using System.Text;

namespace TransferAgent.Core.Parsing;

public enum NameMatch
{
    Match,      // the first name and the surname of the record are both on the document
    Likely,     // the surname matches and the first name is only an initial or a prefix: a person confirms
    Mismatch,   // a different person, as far as the names can tell
    Missing,    // the document prints no name
}

// Compares the name on a document with the name in the admission record. Plain code: it is lenient about how a name is WRITTEN (order,
// case, accents, initials, middle names, hyphens, suffixes) and strict about WHO it is. Anything it cannot settle goes to a person; a name
// mismatch is never an automatic rejection, because a changed legal name is a real case.
public static class NameMatcher
{
    private static readonly HashSet<string> Titles = ["jr", "sr", "ii", "iii", "iv", "phd", "dr", "mr", "ms", "mrs", "mx"];

    public static NameMatch Compare(string recordName, string? documentName)
    {
        var record = Tokens(recordName);
        var doc = Tokens(documentName);
        if (doc.Count == 0) return NameMatch.Missing;
        if (record.Count == 0) return NameMatch.Mismatch;

        var first = record[0];
        var surname = record[^1];
        if (record.Count == 1) return Has(doc, first) ? NameMatch.Match : NameMatch.Mismatch;
        if (!Has(doc, surname)) return NameMatch.Mismatch;              // the surname must be there, whatever the first name
        if (Has(doc, first)) return NameMatch.Match;

        // surname matches, first name does not appear in full: an initial ("J." for Jordan) or a clear prefix ("Jon" for Jonathan)
        var others = doc.Where(t => t != surname && !surname.Contains(t)).ToList();
        var initialOnly = others.Any(t => t.Length == 1 && t[0] == first[0]);
        var prefix = others.Any(t => t.Length >= 3 && (first.StartsWith(t, StringComparison.Ordinal) || t.StartsWith(first, StringComparison.Ordinal)));
        return initialOnly || prefix ? NameMatch.Likely : NameMatch.Mismatch;
    }

    // A name part is on the document as a word, or as two or three adjacent pieces that join up to it ("o" + "brien" for "obrien").
    private static bool Has(List<string> doc, string part)
    {
        if (doc.Contains(part)) return true;
        for (var i = 0; i < doc.Count; i++)
            for (var n = 2; n <= 3 && i + n <= doc.Count; n++)
                if (string.Concat(doc.Skip(i).Take(n)) == part) return true;
        return false;
    }

    // "Lee, Jordan A." -> [jordan, a, lee]; "Jordan A. Lee" -> [jordan, a, lee]; accents and hyphens are folded; titles and suffixes are dropped.
    public static List<string> Tokens(string? name)
    {
        if (string.IsNullOrWhiteSpace(name)) return [];
        var text = name.Trim();
        var comma = text.IndexOf(',');
        if (comma > 0 && comma < text.Length - 1) text = text[(comma + 1)..] + " " + text[..comma];   // surname first

        return Fold(text).Split(' ', StringSplitOptions.RemoveEmptyEntries).Where(t => !Titles.Contains(t)).ToList();
    }

    private static string Fold(string s)
    {
        var sb = new StringBuilder(s.Length);
        foreach (var c in s.Normalize(NormalizationForm.FormD))
        {
            var category = CharUnicodeInfo.GetUnicodeCategory(c);
            if (category == UnicodeCategory.NonSpacingMark) continue;                       // accents
            if (c is '\'' or '’' or '`') continue;                                    // O'Brien is one word: obrien
            sb.Append(char.IsLetter(c) ? char.ToLowerInvariant(c) : ' ');                  // hyphens, dots and digits separate words
        }
        // letters that decomposition leaves alone
        return sb.ToString().Replace("ß", "ss").Replace("ø", "o").Replace("đ", "d").Replace("ł", "l").Replace("æ", "ae");
    }
}

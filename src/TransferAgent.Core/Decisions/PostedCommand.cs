using System.Text.RegularExpressions;

namespace TransferAgent.Core.Decisions;

// Task 7.3: Credit Evaluation staff close a case by replying "POSTED BU-TC-2026-0042" (one line per case). Only the staff's own words count: quoted text
// of the posting email, which contains the same example line, is ignored.
public static partial class PostedCommand
{
    public static IReadOnlyList<string> Parse(string? body, string? subject)
    {
        var ids = new List<string>();
        foreach (var text in new[] { ReplyParser.OwnText(body), subject ?? "" })
            foreach (Match m in Line().Matches(text)) ids.Add(m.Groups[1].Value.ToUpperInvariant());
        return ids.Distinct().ToList();
    }

    public static bool Has(string? body, string? subject) => Parse(body, subject).Count > 0;

    [GeneratedRegex(@"(?:^|\s)POSTED\s+(BU-TC-\d{4}-\d{4})\b", RegexOptions.IgnoreCase | RegexOptions.Multiline)] private static partial Regex Line();
}

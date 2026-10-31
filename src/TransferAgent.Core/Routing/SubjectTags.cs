using System.Text.RegularExpressions;

namespace TransferAgent.Core.Routing;

// Case tag [BU-TC-2026-0042] is added to every subject we send; decision tag [DEC-...] marks an evaluator reply.
public static class SubjectTags
{
    private static readonly Regex Case = new(@"\[(BU-TC-\d{4}-\d{4})\]", RegexOptions.IgnoreCase | RegexOptions.Compiled);
    private static readonly Regex Decision = new(@"\[(DEC-[A-Za-z0-9_.\-]+)\]", RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public static string? FindCaseId(string subject) =>
        Case.Match(subject) is { Success: true } m ? m.Groups[1].Value.ToUpperInvariant() : null;

    public static string? FindDecisionToken(string subject) =>
        Decision.Match(subject) is { Success: true } m ? m.Groups[1].Value : null;
}

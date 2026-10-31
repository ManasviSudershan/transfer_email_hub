using System.Text.RegularExpressions;

namespace TransferAgent.Core.Routing;

// Reads the Authentication-Results header that the receiving server (Gmail) adds. Used by rule R2.
public sealed record AuthenticationResults(bool SpfPass, bool DkimPass, bool DmarcPass, bool DmarcFail, bool HeaderPresent)
{
    // Trusted when SPF or DKIM passed and DMARC did not fail. A missing header is not trusted.
    public bool Passed => HeaderPresent && (SpfPass || DkimPass) && !DmarcFail;

    private static readonly Regex Result = new(@"\b(spf|dkim|dmarc)\s*=\s*([a-z]+)", RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public static AuthenticationResults Parse(string? header)
    {
        if (string.IsNullOrWhiteSpace(header)) return new(false, false, false, false, false);

        var results = Result.Matches(header)
            .Select(m => (Method: m.Groups[1].Value.ToLowerInvariant(), Value: m.Groups[2].Value.ToLowerInvariant()))
            .ToList();
        bool Any(string method, string value) => results.Any(r => r.Method == method && r.Value == value);

        var dmarcPass = Any("dmarc", "pass");
        return new(Any("spf", "pass"), Any("dkim", "pass"), dmarcPass, !dmarcPass && Any("dmarc", "fail"), true);
    }
}

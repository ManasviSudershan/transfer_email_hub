namespace TransferAgent.Core.Routing;

public enum AutoMailKind { None, OwnMessage, AutoReply, Bounce, Bulk }

public sealed record AutoMailVerdict(AutoMailKind Kind, string Reason)
{
    public bool IsAuto => Kind != AutoMailKind.None;
    public static readonly AutoMailVerdict Normal = new(AutoMailKind.None, "");
}

// Routing rule R1 (plan section 5): auto-replies, bounces and newsletters get no reply and no processing.
// Pure code, no AI. Checked in a fixed order so the reason is stable; any single signal is enough.
public static class AutoMailDetector
{
    private static readonly string[] SubjectPrefixes =
    [
        "automatic reply:", "auto reply:", "autoreply:", "auto:", "out of office:", "out of office autoreply",
        "undeliverable:", "undelivered mail returned to sender", "delivery status notification", "mail delivery failed",
        "mail delivery subsystem", "returned mail:", "failure notice",
    ];

    public static AutoMailVerdict Detect(IReadOnlyDictionary<string, string> headers, string fromAddress, string subject, string ownAddress)
    {
        string H(string name) => headers.TryGetValue(name, out var v) ? v.Trim() : "";
        var from = fromAddress.Trim().ToLowerInvariant();

        // The system never accepts mail from its own mailbox (stops it processing what it sent itself).
        if (from.Length > 0 && from == ownAddress.Trim().ToLowerInvariant())
            return new(AutoMailKind.OwnMessage, "sent from the system's own mailbox");

        // RFC 3834: any Auto-Submitted value other than "no" means a machine wrote it.
        var autoSubmitted = H("Auto-Submitted");
        if (autoSubmitted.Length > 0 && !autoSubmitted.StartsWith("no", StringComparison.OrdinalIgnoreCase))
            return new(AutoMailKind.AutoReply, $"Auto-Submitted: {autoSubmitted}");

        // Exchange / Outlook out-of-office and delivery-receipt suppression.
        if (H("X-Auto-Response-Suppress").Length > 0)
            return new(AutoMailKind.AutoReply, "X-Auto-Response-Suppress present");

        if (H("X-Failed-Recipients").Length > 0)
            return new(AutoMailKind.Bounce, "X-Failed-Recipients present");

        // A bounce has an empty envelope sender: Return-Path: <>
        var returnPath = H("Return-Path");
        if (returnPath is "<>" or "<  >")
            return new(AutoMailKind.Bounce, "empty Return-Path (null sender)");

        if (MachineAddress.IsMachine(from))
            return new(AutoMailKind.Bounce, $"sender is a machine address ({from})");

        var precedence = H("Precedence").ToLowerInvariant();
        if (precedence is "bulk" or "junk" or "list" or "auto_reply")
            return new(AutoMailKind.Bulk, $"Precedence: {precedence}");

        if (H("List-Id").Length > 0 || H("List-Unsubscribe").Length > 0)
            return new(AutoMailKind.Bulk, "mailing list / newsletter headers");

        var s = subject.TrimStart().ToLowerInvariant();
        var prefix = SubjectPrefixes.FirstOrDefault(p => s.StartsWith(p, StringComparison.Ordinal));
        if (prefix is not null)
            return new(prefix.StartsWith("undeliver") || prefix.StartsWith("delivery") || prefix.StartsWith("mail delivery") || prefix.StartsWith("returned") || prefix.StartsWith("failure")
                ? AutoMailKind.Bounce : AutoMailKind.AutoReply, $"subject starts with \"{prefix}\"");

        return AutoMailVerdict.Normal;
    }
}

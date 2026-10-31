namespace TransferAgent.Core.Routing;

// Addresses no person reads: never reply to them, never accept them as a student or evaluator.
public static class MachineAddress
{
    // Matched anywhere in the local part: "googlecommunityteam-noreply@google.com" is a machine address too.
    private static readonly string[] Contains =
        ["noreply", "no-reply", "no_reply", "donotreply", "do-not-reply", "do_not_reply"];

    // Matched against the whole local part (after dropping a "+tag"), so a person named "Bounce" is not caught by accident.
    private static readonly string[] Exact =
        ["mailer-daemon", "postmaster", "bounce", "bounces", "notifications", "notification"];

    public static bool IsMachine(string address)
    {
        var at = address.LastIndexOf('@');
        if (at <= 0) return false;
        var local = address[..at].Trim().ToLowerInvariant();
        var plus = local.IndexOf('+');
        if (plus > 0) local = local[..plus]; // "bounces+abc123" style VERP addresses
        return Exact.Contains(local) || Contains.Any(local.Contains);
    }
}

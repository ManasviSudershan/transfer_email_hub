namespace TransferAgent.Core.Routing;

public sealed record SendDecision(bool Allowed, string? Reason)
{
    public static readonly SendDecision Ok = new(true, null);
}

// Guard on outgoing mail: never to the system's own mailbox, never to a machine address. The per-recipient rate limit has been switched off
// (limit 0 = no limit); set MaxPerRecipientPerHour to a number to bring the circuit breaker back.
public static class OutboundRules
{
    public const int MaxPerRecipientPerHour = 0;

    public static SendDecision Check(string to, string ownAddress, int sentToRecipientLastHour, int limit = MaxPerRecipientPerHour)
    {
        var recipient = to.Trim().ToLowerInvariant();
        if (recipient == ownAddress.Trim().ToLowerInvariant())
            return new(false, "recipient is the system's own mailbox");
        if (MachineAddress.IsMachine(recipient))
            return new(false, "recipient is a machine address (no-reply, mailer-daemon, bounce)");
        if (limit > 0 && sentToRecipientLastHour >= limit)
            return new(false, $"rate limit: {sentToRecipientLastHour} emails already sent to this recipient in the last hour (limit {limit})");
        return SendDecision.Ok;
    }
}

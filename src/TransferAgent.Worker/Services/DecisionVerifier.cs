using Microsoft.Extensions.Options;
using TransferAgent.Core.Decisions;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public interface IDecisionVerifier
{
    Task<bool> VerifyAsync(string? token, string senderEmail, CancellationToken ct = default);
}

// Task 6.2: a [DEC-...] tag is trusted only when ALL of these hold: it is well formed; it names a packet we sent; it was sent to the address the reply
// comes from; and the signature matches the case, packet, version and that evaluator. Anything else is a forged, forwarded or edited reply and is
// quarantined. A genuine reply to a packet that is no longer open (already decided, or replaced by a newer one) is not an attack: it gets a short
// explanation and changes nothing (DecisionCapture).
public sealed class DecisionVerifier(PacketRepository packets, IOptions<DecisionOptions> options) : IDecisionVerifier
{
    public async Task<bool> VerifyAsync(string? token, string senderEmail, CancellationToken ct = default)
    {
        var parsed = DecisionToken.Parse(token);
        if (parsed is null || string.IsNullOrWhiteSpace(senderEmail)) return false;
        var packet = await packets.GetAsync(parsed.PacketId, ct);
        if (packet is null || packet.Version != parsed.Version) return false;
        if (!string.Equals(packet.EvaluatorEmail.Trim(), senderEmail.Trim(), StringComparison.OrdinalIgnoreCase)) return false;
        return DecisionToken.Verify(options.Value.Key(), token!, packet.CaseId, senderEmail) == TokenCheck.Valid;
    }
}

using System.Security.Cryptography;
using System.Text;

namespace TransferAgent.Core.Decisions;

public enum TokenCheck { Valid, Malformed, BadSignature }

public sealed record ParsedToken(int PacketId, int Version, string Mac);

// Task 6.2: the [DEC-...] tag in the subject of an evaluator packet. It is an HMAC of the case, the packet, its version and the evaluator's address,
// made with a secret key that only the system has. A reply that was forwarded to someone else, edited, copied to another case, or that answers an
// older version of the packet fails the check. Format: DEC-<packet id>.<version>.<16 hex characters of the HMAC-SHA256>.
public static class DecisionToken
{
    private const int MacChars = 16;

    public static string Create(byte[] key, string caseId, int packetId, int version, string evaluatorEmail) =>
        $"DEC-{packetId}.{version}.{Mac(key, caseId, packetId, version, evaluatorEmail)}";

    public static ParsedToken? Parse(string? token)
    {
        if (string.IsNullOrWhiteSpace(token) || !token.StartsWith("DEC-", StringComparison.OrdinalIgnoreCase)) return null;
        var parts = token[4..].Split('.');
        if (parts.Length != 3 || !int.TryParse(parts[0], out var packet) || !int.TryParse(parts[1], out var version) || packet <= 0 || version <= 0) return null;
        if (parts[2].Length != MacChars || !parts[2].All(Uri.IsHexDigit)) return null;
        return new(packet, version, parts[2].ToLowerInvariant());
    }

    // The packet id and version come from the token itself; the case and the evaluator come from what we know about the sender and the packet.
    public static TokenCheck Verify(byte[] key, string token, string caseId, string evaluatorEmail)
    {
        var parsed = Parse(token);
        if (parsed is null) return TokenCheck.Malformed;
        var expected = Mac(key, caseId, parsed.PacketId, parsed.Version, evaluatorEmail);
        return CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(expected), Encoding.ASCII.GetBytes(parsed.Mac)) ? TokenCheck.Valid : TokenCheck.BadSignature;
    }

    private static string Mac(byte[] key, string caseId, int packetId, int version, string evaluatorEmail)
    {
        var message = $"{caseId.Trim().ToUpperInvariant()}|{packetId}|{version}|{evaluatorEmail.Trim().ToLowerInvariant()}";
        return Convert.ToHexString(HMACSHA256.HashData(key, Encoding.UTF8.GetBytes(message))).ToLowerInvariant()[..MacChars];
    }
}

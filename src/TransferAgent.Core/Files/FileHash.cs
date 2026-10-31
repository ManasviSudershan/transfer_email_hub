using System.Security.Cryptography;

namespace TransferAgent.Core.Files;

public static class FileHash
{
    // Lower-case hex SHA-256: the identity of a file for duplicate detection and the audit trail.
    public static string Sha256Hex(byte[] content) => Convert.ToHexString(SHA256.HashData(content)).ToLowerInvariant();
}

using System.Security.Cryptography;
using System.Text;
using Dapper;
using Microsoft.Data.SqlClient;

namespace TransferAgent.Data;

public sealed record StuckMessage(string MessageId, string? Sender, string? Subject, DateTime ClaimedAt);

// Idempotency by Message-ID (plan section 6.1). A message is CLAIMED before any agent runs (at-most-once), then COMPLETED
// after routing. A claim with no completion means the worker died mid-way: it is reported by GetStuckAsync for a person
// to decide, never silently re-run, because a re-run could send a second receipt or decision email.
public sealed class ProcessedMessageRepository(ISqlConnectionFactory factory)
{
    private const int MaxKeyLength = 400;
    private const int DuplicateKey = 2627;

    // Very long Message-IDs are stored as a hash so they still fit the primary key.
    public static string Key(string messageId)
    {
        var id = messageId.Trim().Trim('<', '>');
        return id.Length <= MaxKeyLength ? id : "sha256:" + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(id)));
    }

    public async Task<bool> IsKnownAsync(string messageId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "SELECT COUNT(*) FROM dbo.processed_messages WHERE message_id = @id", new { id = Key(messageId) }, cancellationToken: ct)) > 0;
    }

    // True if this caller now owns the message. False if it was already claimed or processed (duplicate or restart).
    public async Task<bool> TryClaimAsync(string messageId, string? sender, string? subject, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        try
        {
            await conn.ExecuteAsync(new CommandDefinition(
                "INSERT dbo.processed_messages (message_id, sender, subject) VALUES (@id, @sender, @subject)",
                new { id = Key(messageId), sender, subject = subject is { Length: > 500 } ? subject[..500] : subject }, cancellationToken: ct));
            return true;
        }
        catch (SqlException ex) when (ex.Number == DuplicateKey)
        {
            return false;
        }
    }

    public async Task CompleteAsync(string messageId, string? routedTo, string? outcome, string? caseId = null, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"UPDATE dbo.processed_messages SET status = 'done', routed_to = @routedTo, outcome = @outcome, case_id = @caseId, completed_at = SYSUTCDATETIME()
              WHERE message_id = @id", new { id = Key(messageId), routedTo, outcome = outcome is { Length: > 500 } ? outcome[..500] : outcome, caseId }, cancellationToken: ct));
    }

    // The case each already-processed message belongs to (message key -> case id); messages with no case are left out.
    public async Task<IReadOnlyDictionary<string, string>> GetCaseIdsAsync(IEnumerable<string> messageIds, CancellationToken ct = default)
    {
        var keys = messageIds.Select(Key).Distinct().ToArray();
        if (keys.Length == 0) return new Dictionary<string, string>();
        await using var conn = await factory.OpenAsync(ct);
        var rows = await conn.QueryAsync<(string Id, string CaseId)>(new CommandDefinition(
            "SELECT message_id AS Id, case_id AS CaseId FROM dbo.processed_messages WHERE case_id IS NOT NULL AND message_id IN @keys", new { keys }, cancellationToken: ct));
        return rows.ToDictionary(r => r.Id, r => r.CaseId);
    }

    public async Task<IReadOnlyList<StuckMessage>> GetStuckAsync(TimeSpan olderThan, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<StuckMessage>(new CommandDefinition(
            @"SELECT message_id AS MessageId, sender AS Sender, subject AS Subject, claimed_at AS ClaimedAt
              FROM dbo.processed_messages
              WHERE status = 'processing' AND claimed_at <= @cutoff ORDER BY claimed_at",
            new { cutoff = DateTime.UtcNow - olderThan }, cancellationToken: ct))).ToList();
    }
}

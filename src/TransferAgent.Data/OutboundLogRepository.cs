using Dapper;

namespace TransferAgent.Data;

// Every email the system sends (or refuses to send) is recorded: loop protection reads it, and metrics (task 8.1) will too.
public sealed class OutboundLogRepository(ISqlConnectionFactory factory)
{
    public async Task<int> CountSentLastHourAsync(string to, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "SELECT COUNT(*) FROM dbo.outbound_log WHERE to_address = @to AND blocked = 0 AND sent_at >= DATEADD(HOUR, -1, SYSUTCDATETIME())",
            new { to = to.Trim().ToLowerInvariant() }, cancellationToken: ct));
    }

    public async Task RecordAsync(string to, string subject, string? messageId, string? kind, bool blocked, string? blockReason, string? caseId = null, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"INSERT dbo.outbound_log (to_address, subject, message_id, kind, blocked, block_reason, case_id)
              VALUES (@to, @subject, @messageId, @kind, @blocked, @blockReason, @caseId)",
            new
            {
                to = to.Trim().ToLowerInvariant(),
                subject = subject.Length > 500 ? subject[..500] : subject,
                messageId, kind, blocked, blockReason, caseId,
            }, cancellationToken: ct));
    }
}

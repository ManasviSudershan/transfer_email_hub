using Dapper;

namespace TransferAgent.Data;

public sealed record PostingBatch(int BatchId, string Recipient, int RowCount, DateTime SentAt);

// What the student was last told (task 7.1) and what was sent to Credit Evaluation staff to post (tasks 7.2, 7.3).
public sealed class StatusRepository(ISqlConnectionFactory factory)
{
    public async Task<string?> LastSignatureAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<string?>(new CommandDefinition(
            "SELECT TOP 1 signature FROM dbo.status_notifications WHERE case_id = @caseId ORDER BY notification_id DESC", new { caseId }, cancellationToken: ct));
    }

    public async Task RecordNotificationAsync(string caseId, string signature, string reason, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "INSERT dbo.status_notifications (case_id, signature, reason) VALUES (@caseId, @signature, @reason)", new { caseId, signature, reason }, cancellationToken: ct));
    }

    // Cases whose credit is decided and not yet in a posting list.
    public async Task<IReadOnlyList<string>> GetCasesReadyToPostAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<string>(new CommandDefinition("SELECT case_id FROM dbo.cases WHERE status = 'READY_TO_POST' ORDER BY case_id", cancellationToken: ct))).ToList();
    }

    public async Task<DateTime?> LastBatchAtAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<DateTime?>(new CommandDefinition("SELECT MAX(sent_at) FROM dbo.posting_batches", cancellationToken: ct));
    }

    public async Task<int> AddBatchAsync(string recipient, string messageId, IReadOnlyList<(string CaseId, long CourseId)> items, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var id = await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "INSERT dbo.posting_batches (recipient, row_count, message_id) OUTPUT inserted.batch_id VALUES (@recipient, @n, @messageId)", new { recipient, n = items.Count, messageId }, tx, cancellationToken: ct));
        foreach (var (caseId, courseId) in items)
            await conn.ExecuteAsync(new CommandDefinition("INSERT dbo.posting_items (batch_id, case_id, course_id) VALUES (@id, @caseId, @courseId)", new { id, caseId, courseId }, tx, cancellationToken: ct));
        await tx.CommitAsync(ct);
        return id;
    }

    // courses of a case already handed to staff in an earlier list
    public async Task<IReadOnlyList<long>> GetPostedCourseIdsAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<long>(new CommandDefinition("SELECT course_id FROM dbo.posting_items WHERE case_id = @caseId", new { caseId }, cancellationToken: ct))).ToList();
    }
}

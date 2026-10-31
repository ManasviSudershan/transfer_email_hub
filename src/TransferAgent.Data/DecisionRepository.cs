using Dapper;

namespace TransferAgent.Data;

public sealed record ConfirmedDecision(long CourseId, string Action, string? BuCourse, decimal? Credits, string? Text, DateTime? ConfirmedAt, string ApprovedBy);

public sealed record DecisionRecord(long DecisionId, int PacketId, long CourseId, int ItemNo, string Action, string? BuCourse, decimal? Credits, string? Text, string Source, string Status);

// Evaluator decisions (tasks 6.3 and 6.5): proposed from a reply, final only after CONFIRM.
public sealed class DecisionRepository(ISqlConnectionFactory factory)
{
    public async Task SaveProposedAsync(int packetId, IReadOnlyList<(long CourseId, int ItemNo, string Action, string? BuCourse, decimal? Credits, string? Text)> decisions, string source, string messageId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        foreach (var d in decisions)
        {
            await conn.ExecuteAsync(new CommandDefinition(
                "UPDATE dbo.evaluator_decisions SET status = 'superseded' WHERE packet_id = @packetId AND item_no = @ItemNo AND status = 'proposed'", new { packetId, d.ItemNo }, tx, cancellationToken: ct));
            await conn.ExecuteAsync(new CommandDefinition(
                @"INSERT dbo.evaluator_decisions (packet_id, course_id, item_no, action, bu_course, credits, text, source, message_id)
                  VALUES (@packetId, @CourseId, @ItemNo, @Action, @BuCourse, @Credits, @Text, @source, @messageId)", new { packetId, d.CourseId, d.ItemNo, d.Action, d.BuCourse, d.Credits, d.Text, source, messageId }, tx, cancellationToken: ct));
        }
        await tx.CommitAsync(ct);
    }

    public async Task<IReadOnlyList<DecisionRecord>> GetAsync(int packetId, string status, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<DecisionRecord>(new CommandDefinition(
            @"SELECT decision_id AS DecisionId, packet_id AS PacketId, course_id AS CourseId, item_no AS ItemNo, action AS Action, bu_course AS BuCourse, credits AS Credits, text AS Text, source AS Source, status AS Status
              FROM dbo.evaluator_decisions WHERE packet_id = @packetId AND status = @status ORDER BY item_no", new { packetId, status }, cancellationToken: ct))).ToList();
    }

    public async Task ConfirmAsync(int packetId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.evaluator_decisions SET status = 'confirmed', confirmed_at = SYSUTCDATETIME() WHERE packet_id = @packetId AND status = 'proposed'", new { packetId }, cancellationToken: ct));
    }

    public async Task MarkPacketDecidedAsync(int packetId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.evaluator_packets SET status = 'decided', decided_at = SYSUTCDATETIME() WHERE packet_id = @packetId", new { packetId }, cancellationToken: ct));
    }

    // The confirmed decision of every course of a case, with who made it (for the status email and the posting list).
    public async Task<IReadOnlyList<ConfirmedDecision>> GetConfirmedByCaseAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<ConfirmedDecision>(new CommandDefinition(
            @"SELECT d.course_id AS CourseId, d.action AS Action, d.bu_course AS BuCourse, d.credits AS Credits, d.text AS Text, d.confirmed_at AS ConfirmedAt, p.evaluator_email AS ApprovedBy
              FROM dbo.evaluator_decisions d JOIN dbo.evaluator_packets p ON p.packet_id = d.packet_id
              WHERE p.case_id = @caseId AND d.status = 'confirmed' ORDER BY d.decision_id", new { caseId }, cancellationToken: ct))).ToList();
    }
}

using Dapper;

namespace TransferAgent.Data;

public sealed record PacketRecord(int PacketId, string CaseId, string Department, string EvaluatorEmail, string? EvaluatorName, int Version, string Status, DateTime? SentAt = null);
public sealed record PacketItem(int PacketId, int ItemNo, long CourseId);
public sealed record EvaluatorRow(string Department, string Name, string Email);

// The decision packets sent to evaluators (phase 6) and the evaluators of each department (managed in Azure SQL, edited in SSMS).
public sealed class PacketRepository(ISqlConnectionFactory factory)
{
    public async Task<IReadOnlyList<EvaluatorRow>> GetActiveEvaluatorsAsync(string department, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<EvaluatorRow>(new CommandDefinition(
            "SELECT department AS Department, name AS Name, email AS Email FROM dbo.evaluators WHERE active = 1 AND department = @department ORDER BY id",
            new { department }, cancellationToken: ct))).ToList();
    }

    // A new packet for the same case, department and evaluator gets the next version; the earlier open ones stop being valid.
    public async Task<PacketRecord> CreateAsync(string caseId, string department, string email, string? name, IReadOnlyList<(int ItemNo, long CourseId)> items, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var version = 1 + await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "SELECT ISNULL(MAX(version), 0) FROM dbo.evaluator_packets WHERE case_id = @caseId AND department = @department AND evaluator_email = @email",
            new { caseId, department, email }, tx, cancellationToken: ct));
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.evaluator_packets SET status = 'superseded' WHERE case_id = @caseId AND department = @department AND evaluator_email = @email AND status = 'open'",
            new { caseId, department, email }, tx, cancellationToken: ct));
        var id = await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            @"INSERT dbo.evaluator_packets (case_id, department, evaluator_email, evaluator_name, version) OUTPUT inserted.packet_id
              VALUES (@caseId, @department, @email, @name, @version)", new { caseId, department, email, name, version }, tx, cancellationToken: ct));
        foreach (var (itemNo, courseId) in items)
            await conn.ExecuteAsync(new CommandDefinition("INSERT dbo.packet_items (packet_id, item_no, course_id) VALUES (@id, @itemNo, @courseId)", new { id, itemNo, courseId }, tx, cancellationToken: ct));
        await tx.CommitAsync(ct);
        return new(id, caseId, department, email, name, version, "open");
    }

    public async Task SetMessageIdAsync(int packetId, string messageId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.evaluator_packets SET message_id = @messageId WHERE packet_id = @packetId", new { packetId, messageId }, cancellationToken: ct));
    }

    // A packet that could not be sent is withdrawn, so its courses are offered again on the next run.
    public async Task DeleteUnsentAsync(int packetId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("DELETE dbo.packet_items WHERE packet_id = @packetId; DELETE dbo.evaluator_packets WHERE packet_id = @packetId AND message_id IS NULL", new { packetId }, cancellationToken: ct));
    }

    public async Task<PacketRecord?> GetAsync(int packetId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<PacketRecord>(new CommandDefinition(
            @"SELECT packet_id AS PacketId, case_id AS CaseId, department AS Department, evaluator_email AS EvaluatorEmail, evaluator_name AS EvaluatorName, version AS Version, status AS Status, sent_at AS SentAt
              FROM dbo.evaluator_packets WHERE packet_id = @packetId", new { packetId }, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<PacketRecord>> GetByCaseAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<PacketRecord>(new CommandDefinition(
            @"SELECT packet_id AS PacketId, case_id AS CaseId, department AS Department, evaluator_email AS EvaluatorEmail, evaluator_name AS EvaluatorName, version AS Version, status AS Status, sent_at AS SentAt
              FROM dbo.evaluator_packets WHERE case_id = @caseId ORDER BY packet_id", new { caseId }, cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<PacketItem>> GetItemsAsync(int packetId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<PacketItem>(new CommandDefinition(
            "SELECT packet_id AS PacketId, item_no AS ItemNo, course_id AS CourseId FROM dbo.packet_items WHERE packet_id = @packetId ORDER BY item_no", new { packetId }, cancellationToken: ct))).ToList();
    }

    // Cases whose recommendations are ready but whose packet has not been sent yet.
    public async Task<IReadOnlyList<string>> GetCasesReadyForPacketAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<string>(new CommandDefinition(
            "SELECT DISTINCT c.case_id FROM dbo.courses c JOIN dbo.cases k ON k.case_id = c.case_id WHERE c.status = 'MATCH_PROPOSED' AND k.status = 'READY_FOR_EVALUATOR'",
            cancellationToken: ct))).ToList();
    }
}

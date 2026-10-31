using Dapper;

namespace TransferAgent.Data;

public sealed record UsageTotal(string Agent, int Calls, long InputTokens, long OutputTokens, long CachedTokens);
public sealed record CaseUsage(string CaseId, string Agent, int Calls, long InputTokens, long OutputTokens, long CachedTokens);
public sealed record StepCount(string Step, int Count, int SavedLlmCalls);
public sealed record SourceCount(string Source, int Count);

// One course that had to be asked about (a "maybe"), with every moment on its way to the student being told.
public sealed record CourseTimeline(long CourseId, string CaseId, string Code, DateTime FlaggedAt, DateTime? RequestedAt, DateTime? ReceivedAt, DateTime? PacketSentAt, DateTime? DecidedAt, DateTime? ToldAt, string Status);

public sealed record ReceiptLatency(string CaseId, DateTime PickedUpAt, DateTime ReceiptSentAt);

// Task 8.1: the numbers behind the metrics page. Every query can be limited to some cases (the demo measures its own cases only).
public sealed class MetricsRepository(ISqlConnectionFactory factory)
{
    private static string[] Ids(IEnumerable<string>? caseIds) => caseIds?.ToArray() ?? [];

    public async Task<IReadOnlyList<(string Status, int Count)>> GetCaseCountsAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return (await conn.QueryAsync<(string, int)>(new CommandDefinition(
            "SELECT status, COUNT(*) FROM dbo.cases WHERE (@all = 1 OR case_id IN @ids) GROUP BY status ORDER BY status", new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<CaseUsage>> GetUsageByCaseAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return (await conn.QueryAsync<CaseUsage>(new CommandDefinition(
            @"SELECT case_id AS CaseId, agent AS Agent, COUNT(*) AS Calls, SUM(CAST(input_tokens AS BIGINT)) AS InputTokens, SUM(CAST(output_tokens AS BIGINT)) AS OutputTokens, SUM(CAST(cached_tokens AS BIGINT)) AS CachedTokens
              FROM dbo.llm_usage WHERE case_id IS NOT NULL AND (@all = 1 OR case_id IN @ids) GROUP BY case_id, agent",
            new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<StepCount>> GetReuseStepsAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return (await conn.QueryAsync<StepCount>(new CommandDefinition(
            "SELECT step AS Step, COUNT(*) AS Count, SUM(CAST(saved_llm_call AS INT)) AS SavedLlmCalls FROM dbo.reuse_log WHERE (@all = 1 OR case_id IN @ids) GROUP BY step",
            new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<SourceCount>> GetMatchSourcesAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return (await conn.QueryAsync<SourceCount>(new CommandDefinition(
            "SELECT source AS Source, COUNT(*) AS Count FROM dbo.course_matches WHERE (@all = 1 OR case_id IN @ids) GROUP BY source",
            new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct))).ToList();
    }

    public async Task<int> CountCoursesAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return await conn.ExecuteScalarAsync<int>(new CommandDefinition("SELECT COUNT(*) FROM dbo.courses WHERE (@all = 1 OR case_id IN @ids)",
            new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<CourseTimeline>> GetTimelinesAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return (await conn.QueryAsync<CourseTimeline>(new CommandDefinition(
            @"SELECT c.course_id AS CourseId, c.case_id AS CaseId, c.code AS Code, c.created_at AS FlaggedAt,
                     r.requested_at AS RequestedAt, r.received_at AS ReceivedAt,
                     (SELECT MIN(p.sent_at) FROM dbo.packet_items i JOIN dbo.evaluator_packets p ON p.packet_id = i.packet_id WHERE i.course_id = c.course_id) AS PacketSentAt,
                     d.decided_at AS DecidedAt,
                     (SELECT MIN(n.sent_at) FROM dbo.status_notifications n WHERE n.case_id = c.case_id AND d.decided_at IS NOT NULL AND n.sent_at >= d.decided_at) AS ToldAt,
                     c.status AS Status
              FROM dbo.courses c
              JOIN dbo.syllabus_requests r ON r.course_id = c.course_id
              LEFT JOIN (SELECT course_id, MIN(confirmed_at) AS decided_at FROM dbo.evaluator_decisions WHERE status = 'confirmed' GROUP BY course_id) d ON d.course_id = c.course_id
              WHERE (@all = 1 OR c.case_id IN @ids) ORDER BY c.case_id, c.course_id",
            new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<ReceiptLatency>> GetReceiptLatenciesAsync(IEnumerable<string>? caseIds, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var ids = Ids(caseIds);
        return (await conn.QueryAsync<ReceiptLatency>(new CommandDefinition(
            @"SELECT o.case_id AS CaseId, MIN(m.claimed_at) AS PickedUpAt, MIN(o.sent_at) AS ReceiptSentAt
              FROM dbo.outbound_log o JOIN dbo.processed_messages m ON m.case_id = o.case_id
              WHERE o.kind = 'receipt' AND o.blocked = 0 AND (@all = 1 OR o.case_id IN @ids) GROUP BY o.case_id",
            new { all = caseIds is null ? 1 : 0, ids = ids.Length == 0 ? ["-"] : ids }, cancellationToken: ct))).ToList();
    }
}

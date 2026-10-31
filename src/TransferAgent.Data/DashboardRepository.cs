using Dapper;

namespace TransferAgent.Data;

public sealed record OpenCaseTerm(string CaseId, string? StartTerm, string Status);
public sealed record UsageByModel(string Agent, string? Model, int Calls, long InputTokens, long OutputTokens, long CachedTokens, double AvgMs, int MaxMs);
public sealed record RecentCall(DateTime At, string? CaseId, string Agent, string? Model, int InputTokens, int OutputTokens, int CachedTokens, int? ElapsedMs);
public sealed record MatchResolution(int Equivalency, int Reused, int NewRun);
public sealed record CaseListRow(string CaseId, string Status, DateTime Created, DateTime Updated, int Courses);
public sealed record CourseListRow(string CaseId, string? Code, string? Title, string Status, bool Blocked);

// Everything the dashboard shows. Only case ids, course codes and statuses leave the database here: never a student's name, id or email.
public sealed class DashboardRepository(ISqlConnectionFactory factory)
{
    public async Task<IReadOnlyList<CaseListRow>> GetCasesAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<CaseListRow>(new CommandDefinition(
            @"SELECT k.case_id AS CaseId, k.status AS Status, k.created_at AS Created, k.updated_at AS Updated, (SELECT COUNT(*) FROM dbo.courses c WHERE c.case_id = k.case_id) AS Courses
              FROM dbo.cases k ORDER BY k.case_id DESC", cancellationToken: ct))).ToList();
    }

    // A course held back by a program rule is a MAYBE whose official mapping was blocked.
    public async Task<IReadOnlyList<CourseListRow>> GetCoursesAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<CourseListRow>(new CommandDefinition(
            @"SELECT c.case_id AS CaseId, c.code AS Code, c.title AS Title, c.status AS Status, CAST(CASE WHEN c.match_source = 'official-blocked' THEN 1 ELSE 0 END AS BIT) AS Blocked
              FROM dbo.courses c ORDER BY c.case_id DESC, c.row_no", cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<OpenCaseTerm>> GetOpenCaseTermsAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<OpenCaseTerm>(new CommandDefinition(
            "SELECT k.case_id AS CaseId, s.start_term AS StartTerm, k.status AS Status FROM dbo.cases k JOIN dbo.students s ON s.bu_id = k.bu_id WHERE k.status <> 'CLOSED'", cancellationToken: ct))).ToList();
    }

    // How each course match was resolved: an approved BU equivalency, an earlier model answer reused from the cache, or a new model run.
    public async Task<MatchResolution> GetMatchResolutionAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleAsync<MatchResolution>(new CommandDefinition(
            @"SELECT (SELECT COUNT(*) FROM dbo.courses WHERE match_source = 'official') AS Equivalency,
                     (SELECT COUNT(*) FROM dbo.course_matches WHERE source = 'cache') AS Reused,
                     (SELECT COUNT(*) FROM dbo.course_matches WHERE source = 'ai') AS NewRun", cancellationToken: ct));
    }

    // Model usage per agent and model (every call is recorded in llm_usage with its tokens and time).
    public async Task<IReadOnlyList<UsageByModel>> GetUsageByModelAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<UsageByModel>(new CommandDefinition(
            @"SELECT agent AS Agent, model AS Model, COUNT(*) AS Calls, SUM(CAST(input_tokens AS BIGINT)) AS InputTokens, SUM(CAST(output_tokens AS BIGINT)) AS OutputTokens,
                     SUM(CAST(cached_tokens AS BIGINT)) AS CachedTokens, ISNULL(AVG(CAST(elapsed_ms AS FLOAT)), 0) AS AvgMs, ISNULL(MAX(elapsed_ms), 0) AS MaxMs
              FROM dbo.llm_usage GROUP BY agent, model ORDER BY agent", cancellationToken: ct))).ToList();
    }

    // The latest model calls. The free-text note (a file name or course code) is deliberately not selected: a file name can carry a student's name.
    public async Task<IReadOnlyList<RecentCall>> GetRecentCallsAsync(int count, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<RecentCall>(new CommandDefinition(
            @"SELECT TOP (@count) created_at AS [At], case_id AS CaseId, agent AS Agent, model AS Model, input_tokens AS InputTokens, output_tokens AS OutputTokens,
                     cached_tokens AS CachedTokens, elapsed_ms AS ElapsedMs FROM dbo.llm_usage ORDER BY usage_id DESC", new { count }, cancellationToken: ct))).ToList();
    }
}

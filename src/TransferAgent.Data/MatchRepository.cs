using Dapper;

namespace TransferAgent.Data;

public sealed record CourseMatchRecord(
    string CaseId, long CourseId, string Kind, string? BuCourse, string? ClosestCourse, string? CombinedWith, string Confidence, string? Summary,
    string DecisionJson, string? CandidatesJson, string Source, string? SyllabusSha, string? CatalogVersion, string? Model, int? InputTokens, int? OutputTokens, int? CachedTokens);

// Stored recommendations (course_matches) and the cache of model answers (match_cache, task 5.6).
public sealed class MatchRepository(ISqlConnectionFactory factory)
{
    public async Task SaveAsync(CourseMatchRecord r, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"DELETE dbo.course_matches WHERE course_id = @CourseId;
              INSERT dbo.course_matches (case_id, course_id, kind, bu_course, closest_course, combined_with, confidence, summary, decision_json, candidates_json,
                                         source, syllabus_sha, catalog_version, model, input_tokens, output_tokens, cached_tokens)
              VALUES (@CaseId, @CourseId, @Kind, @BuCourse, @ClosestCourse, @CombinedWith, @Confidence, @Summary, @DecisionJson, @CandidatesJson,
                      @Source, @SyllabusSha, @CatalogVersion, @Model, @InputTokens, @OutputTokens, @CachedTokens)", r, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<CourseMatchRecord>> GetByCaseAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<CourseMatchRecord>(new CommandDefinition(
            @"SELECT case_id AS CaseId, course_id AS CourseId, kind AS Kind, bu_course AS BuCourse, closest_course AS ClosestCourse, combined_with AS CombinedWith,
                     confidence AS Confidence, summary AS Summary, decision_json AS DecisionJson, candidates_json AS CandidatesJson, source AS Source,
                     syllabus_sha AS SyllabusSha, catalog_version AS CatalogVersion, model AS Model, input_tokens AS InputTokens, output_tokens AS OutputTokens, cached_tokens AS CachedTokens
              FROM dbo.course_matches WHERE case_id = @caseId ORDER BY course_id", new { caseId }, cancellationToken: ct))).ToList();
    }

    public async Task<string?> GetCachedAsync(string key, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var json = await conn.QuerySingleOrDefaultAsync<string?>(new CommandDefinition("SELECT result_json FROM dbo.match_cache WHERE cache_key = @key", new { key }, cancellationToken: ct));
        if (json is not null) await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.match_cache SET hits = hits + 1 WHERE cache_key = @key", new { key }, cancellationToken: ct));
        return json;
    }

    public async Task SaveCacheAsync(string key, string json, string? model, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "IF NOT EXISTS (SELECT 1 FROM dbo.match_cache WHERE cache_key = @key) INSERT dbo.match_cache (cache_key, result_json, model) VALUES (@key, @json, @model)",
            new { key, json, model }, cancellationToken: ct));
    }
}

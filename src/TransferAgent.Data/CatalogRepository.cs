using Dapper;
using TransferAgent.Core.Rules;

namespace TransferAgent.Data;

public sealed record BuCourseText(string Code, string Title, string Description, string? Prerequisites);

public sealed class CatalogRepository(ISqlConnectionFactory factory)
{
    public async Task<IReadOnlyList<BuCourseText>> GetBuCoursesAsync(bool onlyMissingOutcomes, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var sql = @"SELECT code AS Code, title AS Title, description AS Description, prerequisites AS Prerequisites
                    FROM dbo.catalog_courses
                    WHERE institution_id = 'BU' AND description IS NOT NULL"
                  + (onlyMissingOutcomes ? " AND outcomes IS NULL" : "") + " ORDER BY code";
        return (await conn.QueryAsync<BuCourseText>(new CommandDefinition(sql, cancellationToken: ct))).ToList();
    }

    // The BU catalog as the program rules need it: code, program, requirement type (Group C marks BU-only courses) and credits.
    public async Task<IReadOnlyList<BuCourse>> GetBuCatalogAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<BuCourse>(new CommandDefinition(
            "SELECT code AS Code, program AS Program, requirement_type AS RequirementType, credits AS Credits FROM dbo.catalog_courses WHERE institution_id = 'BU' ORDER BY code",
            cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyDictionary<string, string>> GetBuTitlesAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<(string Code, string Title)>(new CommandDefinition(
            "SELECT code AS Code, title AS Title FROM dbo.catalog_courses WHERE institution_id = 'BU'", cancellationToken: ct))).ToDictionary(x => x.Code, x => x.Title);
    }

    public async Task SaveOutcomesAsync(string code, string outcomesJson, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.catalog_courses SET outcomes = @outcomesJson, outcomes_origin = 'derived' WHERE institution_id = 'BU' AND code = @code",
            new { code, outcomesJson }, cancellationToken: ct));
    }
}

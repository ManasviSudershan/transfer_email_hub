using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Dapper;
using Microsoft.Data.SqlClient;
using TransferAgent.Core.Formats;

namespace TransferAgent.Data;

// Remembered transcript templates in Azure SQL (table transcript_formats, linked to institutions). Holds layout only, never student data.
public sealed class FormatRepository(ISqlConnectionFactory factory)
{
    private const int DuplicateKey = 2627;
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower, PropertyNameCaseInsensitive = true };

    private sealed record Row(int FormatId, string InstitutionId, string InstitutionName, string Fingerprint, string Status, string? Calendar, string SignatureJson, int TimesSeen, int TimesFlagged);

    private const string Select = @"SELECT f.format_id AS FormatId, f.institution_id AS InstitutionId, i.name AS InstitutionName, f.fingerprint AS Fingerprint,
                                           f.status AS Status, f.calendar AS Calendar, f.signature_json AS SignatureJson, f.times_seen AS TimesSeen, f.times_flagged AS TimesFlagged
                                    FROM dbo.transcript_formats f JOIN dbo.institutions i ON i.institution_id = f.institution_id";

    private static StoredFormat Map(Row r) => new(r.FormatId, r.InstitutionId, r.InstitutionName, r.Fingerprint, r.Status, r.Calendar,
        JsonSerializer.Deserialize<FormatSignature>(r.SignatureJson, Json)!, r.TimesSeen, r.TimesFlagged);

    public async Task<IReadOnlyList<StoredFormat>> GetAllAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<Row>(new CommandDefinition(Select + " ORDER BY f.format_id", cancellationToken: ct))).Select(Map).ToList();
    }

    public async Task<StoredFormat?> GetAsync(int formatId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var row = await conn.QuerySingleOrDefaultAsync<Row>(new CommandDefinition(Select + " WHERE f.format_id = @formatId", new { formatId }, cancellationToken: ct));
        return row is null ? null : Map(row);
    }

    // An unseen school gets an unverified institution row (plan R5b); a known one, matched by normalised name, is reused.
    public async Task<(string Id, string Name)> FindOrCreateInstitutionAsync(string name, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var wanted = FormatMatcher.Normalize(name);
        var existing = (await conn.QueryAsync<(string Id, string Name)>(new CommandDefinition("SELECT institution_id AS Id, name AS Name FROM dbo.institutions", cancellationToken: ct)))
            .FirstOrDefault(i => FormatMatcher.Normalize(i.Name) == wanted);
        if (existing.Id is not null) return existing;

        var id = "I-" + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(wanted)))[..8].ToLowerInvariant();
        try
        {
            await conn.ExecuteAsync(new CommandDefinition(
                "INSERT dbo.institutions (institution_id, name, profile_status) VALUES (@id, @name, 'unverified')",
                new { id, name = name.Trim() }, cancellationToken: ct));
        }
        catch (SqlException ex) when (ex.Number == DuplicateKey) { /* created by a concurrent worker */ }
        return (id, name.Trim());
    }

    // Remembers a new template. If the same fingerprint was stored meanwhile, that row is returned instead.
    public async Task<StoredFormat> InsertAsync(string institutionId, string fingerprint, FormatSignature signature, string? calendar, string? firstSha256, string? model, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        try
        {
            var id = await conn.ExecuteScalarAsync<int>(new CommandDefinition(
                @"INSERT dbo.transcript_formats (institution_id, fingerprint, calendar, signature_json, first_sha256, model)
                  OUTPUT inserted.format_id VALUES (@institutionId, @fingerprint, @calendar, @json, @firstSha256, @model)",
                new { institutionId, fingerprint, calendar = KnownCalendar(calendar), json = JsonSerializer.Serialize(signature, Json), firstSha256, model }, cancellationToken: ct));
            return (await GetAsync(id, ct))!;
        }
        catch (SqlException ex) when (ex.Number == DuplicateKey)
        {
            var row = await conn.QuerySingleAsync<Row>(new CommandDefinition(Select + " WHERE f.fingerprint = @fingerprint", new { fingerprint }, cancellationToken: ct));
            return Map(row);
        }
    }

    // Seen again. `flagged` records that the parse needed a person, so a format that starts misbehaving shows up in the counts.
    public async Task TouchAsync(int formatId, bool flagged, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.transcript_formats SET times_seen = times_seen + 1, times_flagged = times_flagged + @f, last_seen = SYSUTCDATETIME() WHERE format_id = @formatId",
            new { formatId, f = flagged ? 1 : 0 }, cancellationToken: ct));
    }

    // Staff confirm (or retire) a format. Only a verified format's calendar is ever trusted.
    public async Task SetStatusAsync(int formatId, string status, string? calendar, string by, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"UPDATE dbo.transcript_formats SET status = @status, calendar = COALESCE(@calendar, calendar),
                     confirmed_by = @by, confirmed_at = SYSUTCDATETIME() WHERE format_id = @formatId",
            new { formatId, status, calendar = KnownCalendar(calendar), by }, cancellationToken: ct));
    }

    // Removes the remembered formats of the named institutions, and those institutions too when nothing else (catalog, a student's courses, an approved decision) refers to them.
    // For the format evaluation, which re-learns its six synthetic schools from scratch; the institutions BU, NEU and NYU are never touched.
    public async Task DeleteForInstitutionsAsync(IEnumerable<string> institutionNames, CancellationToken ct = default)
    {
        var wanted = institutionNames.Select(FormatMatcher.Normalize).ToHashSet();
        await using var conn = await factory.OpenAsync(ct);
        var ids = (await conn.QueryAsync<(string Id, string Name)>(new CommandDefinition("SELECT institution_id AS Id, name AS Name FROM dbo.institutions", cancellationToken: ct)))
            .Where(i => wanted.Contains(FormatMatcher.Normalize(i.Name)) && i.Id.StartsWith("I-")).Select(i => i.Id).ToArray();
        if (ids.Length == 0) return;
        await conn.ExecuteAsync(new CommandDefinition("DELETE FROM dbo.transcript_formats WHERE institution_id IN @ids", new { ids }, cancellationToken: ct));
        await conn.ExecuteAsync(new CommandDefinition(
            @"DELETE FROM dbo.institutions WHERE institution_id IN @ids
              AND NOT EXISTS (SELECT 1 FROM dbo.catalog_courses c WHERE c.institution_id = institutions.institution_id)
              AND NOT EXISTS (SELECT 1 FROM dbo.courses c WHERE c.institution_id = institutions.institution_id)
              AND NOT EXISTS (SELECT 1 FROM dbo.equivalency_official e WHERE e.institution_id = institutions.institution_id)", new { ids }, cancellationToken: ct));
    }

    private static string? KnownCalendar(string? c) =>
        c is not null && new[] { "semester", "quarter", "trimester", "other" }.Contains(c.ToLowerInvariant()) ? c.ToLowerInvariant() : null;
}

using Dapper;

namespace TransferAgent.Data;

public sealed record LoginCode(long CodeId, string CodeHash, DateTime ExpiresAt, int Attempts, DateTime? UsedAt);

// The one-time sign-in codes of the web portal (login_codes) and the cases of a student. Only a keyed hash of a code is stored.
public sealed class LoginRepository(ISqlConnectionFactory factory)
{
    public async Task CreateAsync(string role, string subject, string codeHash, DateTime expiresAt, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("DELETE dbo.login_codes WHERE created_at < DATEADD(day, -1, SYSUTCDATETIME())", cancellationToken: ct));
        await conn.ExecuteAsync(new CommandDefinition("INSERT dbo.login_codes (role, subject, code_hash, expires_at) VALUES (@role, @subject, @codeHash, @expiresAt)",
            new { role, subject, codeHash, expiresAt }, cancellationToken: ct));
    }

    public async Task<int> CountSinceAsync(string role, string subject, DateTime since, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteScalarAsync<int>(new CommandDefinition("SELECT COUNT(*) FROM dbo.login_codes WHERE role = @role AND subject = @subject AND created_at >= @since",
            new { role, subject, since }, cancellationToken: ct));
    }

    public async Task<LoginCode?> GetLatestAsync(string role, string subject, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<LoginCode>(new CommandDefinition(
            @"SELECT TOP 1 code_id AS CodeId, code_hash AS CodeHash, expires_at AS ExpiresAt, attempts AS Attempts, used_at AS UsedAt
              FROM dbo.login_codes WHERE role = @role AND subject = @subject ORDER BY code_id DESC", new { role, subject }, cancellationToken: ct));
    }

    public async Task AddAttemptAsync(long codeId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.login_codes SET attempts = attempts + 1 WHERE code_id = @codeId", new { codeId }, cancellationToken: ct));
    }

    public async Task MarkUsedAsync(long codeId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.login_codes SET used_at = SYSUTCDATETIME() WHERE code_id = @codeId", new { codeId }, cancellationToken: ct));
    }

    // Only this student's cases: the portal never takes a case id from the browser.
    public async Task<IReadOnlyList<string>> GetStudentCaseIdsAsync(string buId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<string>(new CommandDefinition("SELECT case_id FROM dbo.cases WHERE bu_id = @buId ORDER BY case_id DESC", new { buId }, cancellationToken: ct))).ToList();
    }
}

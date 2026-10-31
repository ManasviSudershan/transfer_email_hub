using Dapper;

namespace TransferAgent.Data;

public sealed record SenderIdentity(bool IsStudent, bool IsEvaluator, string? BuId = null, string? Name = null, string? StartTerm = null, string? Email = null, string? Program = null);

// Looks a sender up in the students and evaluators tables (both managed in Azure SQL).
public sealed record StudentRow(string BuId, string Name, string? StartTerm, string Email, string? Program);

public sealed class IdentityRepository(ISqlConnectionFactory factory)
{
    public async Task<SenderIdentity?> FindByBuIdAsync(string buId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var student = await conn.QuerySingleOrDefaultAsync<StudentRow>(new CommandDefinition(
            "SELECT bu_id AS BuId, name AS Name, start_term AS StartTerm, email AS Email, program AS Program FROM dbo.students WHERE bu_id = @buId", new { buId }, cancellationToken: ct));
        return student is null ? null : new SenderIdentity(true, false, student.BuId, student.Name, student.StartTerm, student.Email, student.Program);
    }

    public async Task<SenderIdentity> FindAsync(string email, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var address = email.Trim().ToLowerInvariant();
        var student = await conn.QuerySingleOrDefaultAsync<StudentRow>(new CommandDefinition(
            "SELECT bu_id AS BuId, name AS Name, start_term AS StartTerm, email AS Email, program AS Program FROM dbo.students WHERE email = @address AND active = 1", new { address }, cancellationToken: ct));
        var isEvaluator = await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "SELECT COUNT(*) FROM dbo.evaluators WHERE email = @address AND active = 1", new { address }, cancellationToken: ct)) > 0;
        return new SenderIdentity(student is not null, isEvaluator, student?.BuId, student?.Name, student?.StartTerm, student?.Email, student?.Program);
    }
}

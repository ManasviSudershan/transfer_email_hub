using Dapper;
using Microsoft.Data.SqlClient;

namespace TransferAgent.Data;

public sealed record CaseRecord(
    string CaseId,
    string BuId,
    string Status,
    string ThreadSubject,
    string? StudentMessageId,
    string? StudentReferences,
    string? ReceiptMessageId,
    DateTime? CreatedAt = null);

public sealed class CaseRepository(ISqlConnectionFactory factory)
{
    private const int DuplicateKey = 2627;

    // BU-TC-2026-0042: numbering restarts each year. UPDATE ... OUTPUT is atomic, so two workers never get the same number.
    public async Task<string> ReserveCaseIdAsync(int year, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        for (var attempt = 0; attempt < 5; attempt++)
        {
            var number = await conn.QuerySingleOrDefaultAsync<int?>(new CommandDefinition(
                "UPDATE dbo.case_counters SET last_number = last_number + 1 OUTPUT inserted.last_number WHERE year = @year",
                new { year }, cancellationToken: ct));
            if (number is not null) return Format(year, number.Value);

            try
            {
                await conn.ExecuteAsync(new CommandDefinition(
                    "INSERT dbo.case_counters (year, last_number) VALUES (@year, 1)", new { year }, cancellationToken: ct));
                return Format(year, 1);
            }
            catch (SqlException ex) when (ex.Number == DuplicateKey)
            {
                // another worker created the year row first: loop and increment it
            }
        }
        throw new InvalidOperationException($"Could not reserve a case number for {year}.");
    }

    public static string Format(int year, int number) => $"BU-TC-{year}-{number:0000}";

    public async Task InsertAsync(CaseRecord c, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"INSERT dbo.cases (case_id, bu_id, status, thread_subject, student_message_id, student_references, receipt_message_id)
              VALUES (@CaseId, @BuId, @Status, @ThreadSubject, @StudentMessageId, @StudentReferences, @ReceiptMessageId)", c, cancellationToken: ct));
    }

    public async Task SetReceiptMessageIdAsync(string caseId, string messageId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.cases SET receipt_message_id = @messageId, updated_at = SYSUTCDATETIME() WHERE case_id = @caseId",
            new { caseId, messageId }, cancellationToken: ct));
    }

    public async Task SetStatusAsync(string caseId, string status, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.cases SET status = @status, updated_at = SYSUTCDATETIME() WHERE case_id = @caseId", new { caseId, status }, cancellationToken: ct));
    }

    public async Task<CaseRecord?> FindAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<CaseRecord>(new CommandDefinition(
            @"SELECT case_id AS CaseId, bu_id AS BuId, status AS Status, thread_subject AS ThreadSubject,
                     student_message_id AS StudentMessageId, student_references AS StudentReferences, receipt_message_id AS ReceiptMessageId, created_at AS CreatedAt
              FROM dbo.cases WHERE case_id = @caseId", new { caseId }, cancellationToken: ct));
    }

    // The registered email of the student who owns the case, or null if there is no such case.
    public async Task<string?> GetOwnerEmailAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<string>(new CommandDefinition(
            "SELECT s.email FROM dbo.cases c JOIN dbo.students s ON s.bu_id = c.bu_id WHERE c.case_id = @caseId",
            new { caseId }, cancellationToken: ct));
    }
}

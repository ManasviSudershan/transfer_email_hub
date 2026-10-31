using Dapper;
using Microsoft.Data.SqlClient;

namespace TransferAgent.Data;

public sealed record HumanReviewCase(string CaseId, string? StudentName, int WaitingSyllabi);
public sealed record RowInReview(string CaseId, string? StudentName, string? Code, string? Title, string? Term, string? ReasonsJson, int? FormatId, string? Calendar);
public sealed record QuarantinedMessage(string Kind, string? Sender, string? Subject, string? Outcome);

// The issues staff have been told about (staff_alerts): one row per issue, so nothing is emailed twice.
public sealed class StaffAlertRepository(ISqlConnectionFactory factory)
{
    private const int DuplicateKey = 2627;

    // True if this issue is new (and is now recorded); false if staff were already told.
    public async Task<bool> TryRecordAsync(string kind, string? caseId, string reason, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        try
        {
            await conn.ExecuteAsync(new CommandDefinition("INSERT dbo.staff_alerts (kind, case_id, reason) VALUES (@kind, @caseId, @reason)",
                new { kind, caseId, reason = reason.Length > 1000 ? reason[..1000] : reason }, cancellationToken: ct));
            return true;
        }
        catch (SqlException ex) when (ex.Number == DuplicateKey) { return false; }
    }

    public async Task MarkEmailedAsync(string kind, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.staff_alerts SET emailed_at = SYSUTCDATETIME() WHERE kind = @kind", new { kind }, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<HumanReviewCase>> GetNewHumanReviewAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<HumanReviewCase>(new CommandDefinition(
            @"SELECT k.case_id AS CaseId, s.name AS StudentName,
                     (SELECT COUNT(*) FROM dbo.syllabus_requests r WHERE r.case_id = k.case_id AND r.status = 'requested' AND r.reminders_sent >= 3) AS WaitingSyllabi
              FROM dbo.cases k LEFT JOIN dbo.students s ON s.bu_id = k.bu_id
              WHERE k.status = 'HUMAN_REVIEW' AND NOT EXISTS (SELECT 1 FROM dbo.staff_alerts a WHERE a.kind = 'human_review:' + k.case_id)
              ORDER BY k.case_id", cancellationToken: ct))).ToList();
    }

    // Courses the rules or the checks held for a person (rule_outcome needs_review) in cases that are still moving and whose staff were not yet told.
    public async Task<IReadOnlyList<RowInReview>> GetNewRowsInReviewAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<RowInReview>(new CommandDefinition(
            @"SELECT c.case_id AS CaseId, s.name AS StudentName, c.code AS Code, c.title AS Title, c.term AS Term, c.rule_reasons_json AS ReasonsJson,
                     c.format_id AS FormatId, c.calendar AS Calendar
              FROM dbo.courses c JOIN dbo.cases k ON k.case_id = c.case_id LEFT JOIN dbo.students s ON s.bu_id = k.bu_id
              WHERE c.rule_outcome = 'needs_review' AND c.status = 'PARSED' AND k.status NOT IN ('HUMAN_REVIEW', 'CLOSED')
                AND NOT EXISTS (SELECT 1 FROM dbo.staff_alerts a WHERE a.kind = 'rows_review:' + c.case_id)
              ORDER BY c.case_id, c.course_id", cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<QuarantinedMessage>> GetNewQuarantinedAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<QuarantinedMessage>(new CommandDefinition(
            @"SELECT 'quarantine:' + CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', p.message_id), 2) AS Kind, p.sender AS Sender, p.subject AS Subject, p.outcome AS Outcome
              FROM dbo.processed_messages p
              WHERE p.status = 'done' AND p.routed_to LIKE '%Quarantine'
                AND NOT EXISTS (SELECT 1 FROM dbo.staff_alerts a WHERE a.kind = 'quarantine:' + CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', p.message_id), 2))
              ORDER BY p.claimed_at", cancellationToken: ct))).ToList();
    }
}

public sealed record UnansweredPacket(int PacketId, string CaseId, string Department, string EvaluatorEmail, string? EvaluatorName, int Version, string MessageId,
    DateTime SentAt, string? StudentName, int TotalItems, int RemindersDone);
public sealed record WaitingItem(int ItemNo, string? Code, string? Title);

// Evaluator packets that still have a course waiting for a decision, and which reminders they have had (packet_reminders).
public sealed class PacketReminderRepository(ISqlConnectionFactory factory)
{
    public async Task<IReadOnlyList<UnansweredPacket>> GetUnansweredAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<UnansweredPacket>(new CommandDefinition(
            @"SELECT p.packet_id AS PacketId, p.case_id AS CaseId, p.department AS Department, p.evaluator_email AS EvaluatorEmail, p.evaluator_name AS EvaluatorName,
                     p.version AS Version, p.message_id AS MessageId, p.sent_at AS SentAt, s.name AS StudentName,
                     (SELECT COUNT(*) FROM dbo.packet_items i WHERE i.packet_id = p.packet_id) AS TotalItems,
                     ISNULL((SELECT MAX(r.stage) FROM dbo.packet_reminders r WHERE r.packet_id = p.packet_id), 0) AS RemindersDone
              FROM dbo.evaluator_packets p JOIN dbo.cases k ON k.case_id = p.case_id LEFT JOIN dbo.students s ON s.bu_id = k.bu_id
              WHERE p.status = 'open' AND p.message_id IS NOT NULL
                AND EXISTS (SELECT 1 FROM dbo.packet_items i JOIN dbo.courses c ON c.course_id = i.course_id WHERE i.packet_id = p.packet_id AND c.status = 'WITH_EVALUATOR')
              ORDER BY p.packet_id", cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<WaitingItem>> GetWaitingItemsAsync(int packetId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<WaitingItem>(new CommandDefinition(
            @"SELECT i.item_no AS ItemNo, c.code AS Code, c.title AS Title FROM dbo.packet_items i JOIN dbo.courses c ON c.course_id = i.course_id
              WHERE i.packet_id = @packetId AND c.status = 'WITH_EVALUATOR' ORDER BY i.item_no", new { packetId }, cancellationToken: ct))).ToList();
    }

    public async Task RecordAsync(int packetId, int stage, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "IF NOT EXISTS (SELECT 1 FROM dbo.packet_reminders WHERE packet_id = @packetId AND stage = @stage) INSERT dbo.packet_reminders (packet_id, stage) VALUES (@packetId, @stage)",
            new { packetId, stage }, cancellationToken: ct));
    }
}

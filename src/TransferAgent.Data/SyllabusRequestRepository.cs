using Dapper;

namespace TransferAgent.Data;

// Which courses a syllabus was asked for, and whether it has arrived. One row per course (a course is asked for once).
public sealed class SyllabusRequestRepository(ISqlConnectionFactory factory)
{
    public sealed record SyllabusRequest(long RequestId, string CaseId, long CourseId, DateTime RequestedAt, int RemindersSent, string Status);

    public async Task AddAsync(string caseId, long courseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "IF NOT EXISTS (SELECT 1 FROM dbo.syllabus_requests WHERE course_id = @courseId) INSERT dbo.syllabus_requests (case_id, course_id) VALUES (@caseId, @courseId)",
            new { caseId, courseId }, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<SyllabusRequest>> GetByCaseAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<SyllabusRequest>(new CommandDefinition(
            @"SELECT request_id AS RequestId, case_id AS CaseId, course_id AS CourseId, requested_at AS RequestedAt, reminders_sent AS RemindersSent, status AS Status
              FROM dbo.syllabus_requests WHERE case_id = @caseId ORDER BY request_id", new { caseId }, cancellationToken: ct))).ToList();
    }

    // A request that is still waiting, with what the student needs to be told about the course.
    public sealed record OpenRequest(long RequestId, long CourseId, string? Code, string? Title, string? InstitutionId, string? School);

    public async Task<IReadOnlyList<OpenRequest>> GetOpenAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<OpenRequest>(new CommandDefinition(
            @"SELECT r.request_id AS RequestId, r.course_id AS CourseId, c.code AS Code, c.title AS Title, c.institution_id AS InstitutionId, i.name AS School
              FROM dbo.syllabus_requests r
              JOIN dbo.courses c ON c.course_id = r.course_id
              LEFT JOIN dbo.institutions i ON i.institution_id = c.institution_id
              WHERE r.case_id = @caseId AND r.status = 'requested' ORDER BY r.request_id", new { caseId }, cancellationToken: ct))).ToList();
    }

    // The syllabus arrived: as a stored document, or as a link. Only a request that is still open can be completed.
    public async Task<bool> MarkReceivedAsync(long requestId, long? docId, string? url, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteAsync(new CommandDefinition(
            @"UPDATE dbo.syllabus_requests SET status = 'received', received_at = SYSUTCDATETIME(), received_doc_id = @docId, source_url = @url
              WHERE request_id = @requestId AND status = 'requested'", new { requestId, docId, url }, cancellationToken: ct)) > 0;
    }

    // Every open request of every case, for the reminder check.
    public sealed record OpenRequestDetail(long RequestId, string CaseId, DateTime RequestedAt, int RemindersSent, string? Code, string? Title, string? School);

    public async Task<IReadOnlyList<OpenRequestDetail>> GetAllOpenAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<OpenRequestDetail>(new CommandDefinition(
            @"SELECT r.request_id AS RequestId, r.case_id AS CaseId, r.requested_at AS RequestedAt, r.reminders_sent AS RemindersSent, c.code AS Code, c.title AS Title, i.name AS School
              FROM dbo.syllabus_requests r
              JOIN dbo.courses c ON c.course_id = r.course_id
              LEFT JOIN dbo.institutions i ON i.institution_id = c.institution_id
              WHERE r.status = 'requested' ORDER BY r.case_id, r.request_id", cancellationToken: ct))).ToList();
    }

    // reminders_sent: 1 and 2 are reminders; 3 means the case was handed to a person.
    public async Task MarkRemindedAsync(string caseId, int level, DateTime at, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.syllabus_requests SET reminders_sent = @level, last_reminder_at = @at WHERE case_id = @caseId AND status = 'requested'",
            new { caseId, level, at }, cancellationToken: ct));
    }

    // Where each received syllabus of a case is: a stored document, or a link.
    public sealed record ReceivedSyllabus(long CourseId, long? DocId, string? SourceUrl);

    public async Task<IReadOnlyList<ReceivedSyllabus>> GetReceivedAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<ReceivedSyllabus>(new CommandDefinition(
            "SELECT course_id AS CourseId, received_doc_id AS DocId, source_url AS SourceUrl FROM dbo.syllabus_requests WHERE case_id = @caseId AND status = 'received'",
            new { caseId }, cancellationToken: ct))).ToList();
    }

    // Cases that have a received syllabus no recommendation has been made for yet (a model failure earlier, or a restart).
    public async Task<IReadOnlyList<string>> GetCasesWithUnmatchedAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<string>(new CommandDefinition(
            "SELECT DISTINCT c.case_id FROM dbo.courses c JOIN dbo.syllabus_requests r ON r.course_id = c.course_id AND r.status = 'received' WHERE c.status = 'SYLLABUS_RECEIVED'",
            cancellationToken: ct))).ToList();
    }
}

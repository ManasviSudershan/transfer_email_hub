using Dapper;

namespace TransferAgent.Data;

// status: 'stored' (file saved under the case) or 'rejected' (only the hash and the reason are kept; the file is never written).
public sealed record DocumentRecord(
    string? CaseId,
    string MessageId,
    string FileName,
    string? ContentType,
    long SizeBytes,
    string Sha256,
    string Status,
    string? RejectReason,
    string? Path);

public sealed class DocumentRepository(ISqlConnectionFactory factory)
{
    public async Task<long> RecordAsync(DocumentRecord d, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteScalarAsync<long>(new CommandDefinition(
            @"INSERT dbo.documents (case_id, message_id, file_name, content_type, size_bytes, sha256, status, reject_reason, path)
              OUTPUT inserted.doc_id
              VALUES (@CaseId, @MessageId, @FileName, @ContentType, @SizeBytes, @Sha256, @Status, @RejectReason, @Path)",
            d with { FileName = d.FileName.Length > 300 ? d.FileName[..300] : d.FileName }, cancellationToken: ct));
    }

    // What the content check (task 3.8) found: verified | not_a_transcript | no_courses | scanned | not_readable_yet | school_unknown |
    // name_missing | name_uncertain | name_mismatch | needs_looking_at | check_failed. The reason never contains a personal name.
    public async Task SetContentAsync(long docId, string status, string? reason, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.documents SET content_status = @status, content_reason = @reason, content_checked_at = SYSUTCDATETIME() WHERE doc_id = @docId",
            new { docId, status, reason = reason is { Length: > 500 } ? reason[..500] : reason }, cancellationToken: ct));
    }

    // kind: unclassified (default) | syllabus (attached to a course) | unassigned (a syllabus reply file that fits no outstanding course)
    public async Task SetKindAsync(long docId, string kind, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.documents SET kind = @kind WHERE doc_id = @docId", new { docId, kind }, cancellationToken: ct));
    }

    // Files the student sent in answer to an evaluator's question (kind 'info_answer'), to go with the next packet.
    public async Task<IReadOnlyList<StoredDocument>> GetInfoAnswerFilesAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<StoredDocument>(new CommandDefinition(
            @"SELECT doc_id AS DocId, file_name AS FileName, sha256 AS Sha256, path AS Path, content_status AS ContentStatus, content_reason AS ContentReason
              FROM dbo.documents WHERE case_id = @caseId AND status = 'stored' AND kind = 'info_answer' ORDER BY doc_id", new { caseId }, cancellationToken: ct))).ToList();
    }

    public sealed record StoredDocument(long DocId, string FileName, string Sha256, string Path, string? ContentStatus, string? ContentReason);

    // Stored documents of a case, for listing.
    public async Task<IReadOnlyList<StoredDocument>> GetStoredAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<StoredDocument>(new CommandDefinition(
            @"SELECT doc_id AS DocId, file_name AS FileName, sha256 AS Sha256, path AS Path, content_status AS ContentStatus, content_reason AS ContentReason
              FROM dbo.documents WHERE case_id = @caseId AND status = 'stored' ORDER BY doc_id", new { caseId }, cancellationToken: ct))).ToList();
    }

    // The documents a retry should look at: never checked, or the check failed because of a fault of ours.
    public async Task<IReadOnlyList<StoredDocument>> GetPendingReviewAsync(string caseId, CancellationToken ct = default) =>
        (await GetStoredAsync(caseId, ct)).Where(d => d.ContentStatus is null or "check_failed").ToList();

    public async Task<bool> HasStoredAsync(string caseId, string sha256, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteScalarAsync<int>(new CommandDefinition(
            "SELECT COUNT(*) FROM dbo.documents WHERE case_id = @caseId AND sha256 = @sha256 AND status = 'stored'",
            new { caseId, sha256 }, cancellationToken: ct)) > 0;
    }
}

using Dapper;

namespace TransferAgent.Data;

// One course as printed on a document, plus what the rules decided. Credits are exactly as printed (no conversion in CreditsRaw);
// CreditsBu is the converted value from the rules engine.
public sealed record CourseRow(
    string CaseId,
    long DocId,
    int RowNo,
    string? InstitutionId,
    int? FormatId,
    string? Code,
    string? Title,
    decimal? CreditsRaw,
    decimal? CreditsEarned,
    string? Calendar,
    string? Grade,
    string? Result,
    string? Term,
    string? ConfidenceJson,
    string? ParseFlagsJson,
    string RuleOutcome,
    decimal? CreditsBu,
    string RuleReasonsJson,
    string RuleNotesJson,
    bool EvaluatorConfirms);

public sealed class CourseRepository(ISqlConnectionFactory factory)
{
    // Replaces everything stored for the document, so reviewing a document twice never duplicates its courses.
    public async Task ReplaceForDocumentAsync(long docId, IReadOnlyList<CourseRow> rows, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var t = (Microsoft.Data.SqlClient.SqlTransaction)tx;
        await conn.ExecuteAsync("DELETE FROM dbo.courses WHERE doc_id = @docId", new { docId }, t);
        await conn.ExecuteAsync(
            @"INSERT dbo.courses (case_id, doc_id, row_no, institution_id, format_id, code, title, credits_raw, credits_earned, calendar, grade, result, term,
                                  confidence_json, parse_flags_json, rule_outcome, credits_bu, rule_reasons_json, rule_notes_json, evaluator_confirms)
              VALUES (@CaseId, @DocId, @RowNo, @InstitutionId, @FormatId, @Code, @Title, @CreditsRaw, @CreditsEarned, @Calendar, @Grade, @Result, @Term,
                      @ConfidenceJson, @ParseFlagsJson, @RuleOutcome, @CreditsBu, @RuleReasonsJson, @RuleNotesJson, @EvaluatorConfirms)", rows, t);
        await tx.CommitAsync(ct);
    }

    // What the lookup decided for one course. Status: MATCHED (an approved decision was applied) or MAYBE (a syllabus and an evaluator are needed).
    public async Task SetMatchAsync(long courseId, string status, string? buCourse, string source, int? officialId, string? detailJson, string? programFlagsJson, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"UPDATE dbo.courses SET status = @status, bu_course = @buCourse, match_source = @source, official_id = @officialId,
                     match_detail_json = @detailJson, program_flags_json = @programFlagsJson WHERE course_id = @courseId",
            new { courseId, status, buCourse, source, officialId, detailJson, programFlagsJson }, cancellationToken: ct));
    }

    public async Task SetStatusAsync(long courseId, string status, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.courses SET status = @status WHERE course_id = @courseId", new { courseId, status }, cancellationToken: ct));
    }

    // Rows with their database id and match state, for the lookup stage and for listings.
    public sealed record CourseMatchRow(long CourseId, string CaseId, long DocId, int RowNo, string? InstitutionId, string? Code, string? Title, decimal? CreditsRaw,
        string RuleOutcome, decimal? CreditsBu, string Status, string? BuCourse, string? MatchSource, string? MatchDetailJson, string? ProgramFlagsJson);

    public async Task<IReadOnlyList<CourseMatchRow>> GetForMatchingAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<CourseMatchRow>(new CommandDefinition(
            @"SELECT course_id AS CourseId, case_id AS CaseId, doc_id AS DocId, row_no AS RowNo, institution_id AS InstitutionId, code AS Code, title AS Title,
                     credits_raw AS CreditsRaw, rule_outcome AS RuleOutcome, credits_bu AS CreditsBu, status AS Status, bu_course AS BuCourse,
                     match_source AS MatchSource, match_detail_json AS MatchDetailJson, program_flags_json AS ProgramFlagsJson
              FROM dbo.courses WHERE case_id = @caseId ORDER BY doc_id, row_no", new { caseId }, cancellationToken: ct))).ToList();
    }

    public async Task<IReadOnlyList<CourseRow>> GetByCaseAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<CourseRow>(new CommandDefinition(
            @"SELECT case_id AS CaseId, doc_id AS DocId, row_no AS RowNo, institution_id AS InstitutionId, format_id AS FormatId, code AS Code, title AS Title,
                     credits_raw AS CreditsRaw, credits_earned AS CreditsEarned, calendar AS Calendar, grade AS Grade, result AS Result, term AS Term,
                     confidence_json AS ConfidenceJson, parse_flags_json AS ParseFlagsJson, rule_outcome AS RuleOutcome, credits_bu AS CreditsBu,
                     rule_reasons_json AS RuleReasonsJson, rule_notes_json AS RuleNotesJson, evaluator_confirms AS EvaluatorConfirms
              FROM dbo.courses WHERE case_id = @caseId ORDER BY doc_id, row_no", new { caseId }, cancellationToken: ct))).ToList();
    }
}

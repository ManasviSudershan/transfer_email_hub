using Dapper;
using TransferAgent.Core.Equivalency;

namespace TransferAgent.Data;

// equivalency_official (decisions to reuse) and equivalency_suggested (workbook hints), plus the reuse counters.
public sealed class EquivalencyRepository(ISqlConnectionFactory factory, FormatRepository institutions)
{
    private sealed record OfficialRow(int EquivalencyId, string InstitutionId, string CodeNormalised, decimal? Credits, string BuCourse, decimal? BuCredits,
        string Scope, string Status, DateTime? ValidFrom, DateTime? ValidTo, string? ApprovedBy, DateTime? ApprovedAt);

    public async Task<IReadOnlyList<OfficialEquivalency>> GetOfficialAsync(string institutionId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var rows = await conn.QueryAsync<OfficialRow>(new CommandDefinition(
            @"SELECT equivalency_id AS EquivalencyId, institution_id AS InstitutionId, code_normalised AS CodeNormalised, credits AS Credits, bu_course AS BuCourse,
                     bu_credits AS BuCredits, scope AS Scope, status AS Status, valid_from AS ValidFrom, valid_to AS ValidTo, approved_by AS ApprovedBy, approved_at AS ApprovedAt
              FROM dbo.equivalency_official WHERE institution_id = @institutionId", new { institutionId }, cancellationToken: ct));
        return rows.Select(r => new OfficialEquivalency(r.EquivalencyId, r.InstitutionId, r.CodeNormalised, r.Credits, r.BuCourse, r.BuCredits, r.Scope, r.Status,
            r.ValidFrom is null ? null : DateOnly.FromDateTime(r.ValidFrom.Value), r.ValidTo is null ? null : DateOnly.FromDateTime(r.ValidTo.Value), r.ApprovedBy, r.ApprovedAt)).ToList();
    }

    // The workbook's hints for a school (Northeastern and NYU). Rows without a code cannot be looked up and are left out.
    public async Task<IReadOnlyList<SuggestedEquivalency>> GetSuggestedAsync(string institutionId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<SuggestedEquivalency>(new CommandDefinition(
            @"SELECT institution_id AS InstitutionId, code AS Code, bu_course AS BuCourse, match_level AS MatchLevel, notes AS Notes
              FROM dbo.equivalency_suggested WHERE institution_id = @institutionId AND code IS NOT NULL", new { institutionId }, cancellationToken: ct))).ToList();
    }

    public sealed record InstitutionInfo(string Id, string Name, bool Verified);

    public async Task<IReadOnlyDictionary<string, InstitutionInfo>> GetInstitutionsAsync(IEnumerable<string> ids, CancellationToken ct = default)
    {
        var list = ids.Distinct().ToArray();
        if (list.Length == 0) return new Dictionary<string, InstitutionInfo>();
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<(string Id, string Name, string? Status)>(new CommandDefinition(
            "SELECT institution_id AS Id, name AS Name, profile_status AS Status FROM dbo.institutions WHERE institution_id IN @list", new { list }, cancellationToken: ct)))
            .ToDictionary(x => x.Id, x => new InstitutionInfo(x.Id, x.Name, x.Status == "verified"));
    }

    // A decision was reused: count it, and log that the AI matcher was not needed (the cost-saving metric, plan section 6.4b).
    public async Task RecordReuseAsync(int equivalencyId, string caseId, long courseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition("UPDATE dbo.equivalency_official SET times_reused = times_reused + 1 WHERE equivalency_id = @equivalencyId", new { equivalencyId }, cancellationToken: ct));
        await conn.ExecuteAsync(new CommandDefinition(
            "INSERT dbo.reuse_log (case_id, course_id, step, saved_llm_call, detail) VALUES (@caseId, @courseId, 'exact', 1, @detail)",
            new { caseId, courseId, detail = $"equivalency {equivalencyId}" }, cancellationToken: ct));
    }

    // Task 1.7: the synthetic approved decisions behind case A1 to A3, plus the two demo schools. Safe to run again: nothing is duplicated.
    public async Task<int> SeedDemoAsync(CancellationToken ct = default)
    {
        var lakeshore = await institutions.FindOrCreateInstitutionAsync("Lakeshore Community College", ct);
        await institutions.FindOrCreateInstitutionAsync("Harbor College", ct);

        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.institutions SET calendar = 'semester', profile_status = 'verified', country = 'US' WHERE institution_id = @id AND calendar IS NULL", new { id = lakeshore.Id }, cancellationToken: ct));

        var before = await conn.ExecuteScalarAsync<int>(new CommandDefinition("SELECT COUNT(*) FROM dbo.equivalency_official WHERE institution_id = @id", new { id = lakeshore.Id }, cancellationToken: ct));
        foreach (var (code, title, bu, buCredits) in new[]
                 {
                     ("MATH 151", "Calculus I", "CAS MA 123", 4m),
                     ("ECON 201", "Principles of Microeconomics", "CAS EC 101", 4m),
                     ("PSYC 101", "General Psychology", "CAS PS 101", 4m),
                 })
        {
            await conn.ExecuteAsync(new CommandDefinition(
                @"IF NOT EXISTS (SELECT 1 FROM dbo.equivalency_official WHERE institution_id = @inst AND code_normalised = @code AND credits = 4)
                  INSERT dbo.equivalency_official (institution_id, code_normalised, code_as_printed, title, credits, bu_course, bu_credits, approved_by, approved_at, scope, status, valid_from, catalog_version, notes)
                  VALUES (@inst, @code, @code, @title, 4, @bu, @buCredits, 'synthetic seed (Credit Evaluation)', '2025-09-01', 'reusable', 'active', '2025-01-01', '2025-26', 'synthetic demo decision for case A')",
                new { inst = lakeshore.Id, code = CourseCode.Normalise(code), title, bu, buCredits }, cancellationToken: ct));
        }
        return await conn.ExecuteScalarAsync<int>(new CommandDefinition("SELECT COUNT(*) FROM dbo.equivalency_official WHERE institution_id = @id", new { id = lakeshore.Id }, cancellationToken: ct)) - before;
    }

    // An approved decision becomes a reusable official equivalency (task 6.5): the next student with the same course at the same school gets it applied
    // without a model call or an evaluator. Not added when an active one for this school, code and credits already exists.
    public async Task<bool> AddApprovedAsync(string institutionId, string codeNormalised, string? codeAsPrinted, string? title, decimal? credits, string buCourse, decimal? buCredits,
        string approvedBy, string? syllabusHash, string notes, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteAsync(new CommandDefinition(
            @"IF NOT EXISTS (SELECT 1 FROM dbo.equivalency_official WHERE institution_id = @institutionId AND code_normalised = @codeNormalised AND ISNULL(credits, -1) = ISNULL(@credits, -1) AND status = 'active' AND bu_course = @buCourse)
                INSERT dbo.equivalency_official (institution_id, code_normalised, code_as_printed, title, credits, bu_course, bu_credits, approved_by, approved_at, scope, status, syllabus_hash, notes)
                VALUES (@institutionId, @codeNormalised, @codeAsPrinted, @title, @credits, @buCourse, @buCredits, @approvedBy, SYSUTCDATETIME(), 'reusable', 'active', @syllabusHash, @notes)",
            new { institutionId, codeNormalised, codeAsPrinted, title, credits, buCourse, buCredits, approvedBy, syllabusHash, notes }, cancellationToken: ct)) > 0;
    }

    public sealed record Approval(int EquivalencyId, string? ApprovedBy, DateTime? ApprovedAt);

    // Who approved the standing decision that matched a course (the posting list names the approver).
    public async Task<Approval?> FindApprovalAsync(string institutionId, string codeNormalised, decimal? credits, string buCourse, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QueryFirstOrDefaultAsync<Approval>(new CommandDefinition(
            @"SELECT TOP 1 equivalency_id AS EquivalencyId, approved_by AS ApprovedBy, approved_at AS ApprovedAt FROM dbo.equivalency_official
              WHERE institution_id = @institutionId AND code_normalised = @codeNormalised AND bu_course = @buCourse AND ISNULL(credits, -1) = ISNULL(@credits, -1) AND status = 'active'
              ORDER BY approved_at DESC, equivalency_id DESC", new { institutionId, codeNormalised, credits, buCourse }, cancellationToken: ct));
    }
}

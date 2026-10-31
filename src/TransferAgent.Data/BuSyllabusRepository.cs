using System.Text;
using Dapper;
using TransferAgent.Core.Files;
using TransferAgent.Core.Matching;

namespace TransferAgent.Data;

public sealed record BuSyllabusRow(
    string InstitutionId, string CourseCode, string? Term, string? Version, string? Title, decimal? Units,
    string FileName, int SizeBytes, string Sha256, int PageCount, string TextContent, byte[] Pdf);

public enum SyllabusLoad { Added, Unchanged, NewVersion }

public sealed record SyllabusCoverage(string Code, string Title, string? Term, string? Version, DateTime? LastUpdated, int Versions);

// The simulated BU portal's syllabus store (task 1.10): one current PDF per BU course, kept in Azure SQL with its extracted text and the
// history of earlier versions. The matcher (phase 5) reads the current row of each candidate BU course.
public sealed class BuSyllabusRepository(ISqlConnectionFactory factory)
{
    // Same bytes: nothing to do. A different file for the same course becomes the current version, and the old one is kept as history.
    public async Task<SyllabusLoad> UpsertAsync(BuSyllabusRow r, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var existing = (await conn.QueryAsync<(string Sha, bool Current)>(new CommandDefinition(
            "SELECT sha256 AS Sha, is_current AS [Current] FROM dbo.bu_syllabi WHERE institution_id = @InstitutionId AND course_code = @CourseCode",
            r, tx, cancellationToken: ct))).ToList();
        if (existing.Any(e => e.Sha == r.Sha256 && e.Current))
        {
            // the same file: only its description (term, version, title, units) may have been read better since it was loaded
            await conn.ExecuteAsync(new CommandDefinition(
                "UPDATE dbo.bu_syllabi SET term = @Term, version = @Version, title = @Title, units = @Units WHERE institution_id = @InstitutionId AND course_code = @CourseCode AND sha256 = @Sha256",
                r, tx, cancellationToken: ct));
            await tx.CommitAsync(ct);
            return SyllabusLoad.Unchanged;
        }

        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE dbo.bu_syllabi SET is_current = 0 WHERE institution_id = @InstitutionId AND course_code = @CourseCode", r, tx, cancellationToken: ct));
        if (existing.Any(e => e.Sha == r.Sha256))
            await conn.ExecuteAsync(new CommandDefinition(   // an earlier version comes back
                "UPDATE dbo.bu_syllabi SET is_current = 1, last_updated = SYSUTCDATETIME() WHERE institution_id = @InstitutionId AND course_code = @CourseCode AND sha256 = @Sha256", r, tx, cancellationToken: ct));
        else
            await conn.ExecuteAsync(new CommandDefinition(
                @"INSERT dbo.bu_syllabi (institution_id, course_code, term, version, title, units, file_name, size_bytes, sha256, page_count, text_content, pdf)
                  VALUES (@InstitutionId, @CourseCode, @Term, @Version, @Title, @Units, @FileName, @SizeBytes, @Sha256, @PageCount, @TextContent, @Pdf)", r, tx, cancellationToken: ct));
        await tx.CommitAsync(ct);
        return existing.Count == 0 ? SyllabusLoad.Added : SyllabusLoad.NewVersion;
    }

    // Every catalog course of the institution with its current syllabus (if any).
    public async Task<IReadOnlyList<SyllabusCoverage>> GetCoverageAsync(string institutionId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<SyllabusCoverage>(new CommandDefinition(
            @"SELECT c.code AS Code, c.title AS Title, s.term AS Term, s.version AS Version, s.last_updated AS LastUpdated,
                     (SELECT COUNT(*) FROM dbo.bu_syllabi a WHERE a.institution_id = c.institution_id AND a.course_code = c.code) AS Versions
              FROM dbo.catalog_courses c
              LEFT JOIN dbo.bu_syllabi s ON s.institution_id = c.institution_id AND s.course_code = c.code AND s.is_current = 1
              WHERE c.institution_id = @institutionId ORDER BY c.code", new { institutionId }, cancellationToken: ct))).ToList();
    }

    // The current text of a BU course's syllabus, for the matcher.
    public async Task<string?> GetCurrentTextAsync(string institutionId, string courseCode, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<string?>(new CommandDefinition(
            "SELECT text_content FROM dbo.bu_syllabi WHERE institution_id = @institutionId AND course_code = @courseCode AND is_current = 1",
            new { institutionId, courseCode }, cancellationToken: ct));
    }

    public async Task<byte[]?> GetCurrentPdfAsync(string institutionId, string courseCode, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<byte[]?>(new CommandDefinition(
            "SELECT pdf FROM dbo.bu_syllabi WHERE institution_id = @institutionId AND course_code = @courseCode AND is_current = 1",
            new { institutionId, courseCode }, cancellationToken: ct));
    }

    // Tasks 5.1 / 5.9: every BU catalog course with the text to search: its official syllabus when it has one, otherwise the bulletin
    // description and outcomes. BU-only courses (Group C) are marked so they are never offered.
    public async Task<IReadOnlyList<BuCorpusEntry>> GetCorpusAsync(string buOnlyMarker, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var rows = await conn.QueryAsync<(string Code, string Title, decimal? Credits, string? Req, string? Syllabus, string? Description, string? Outcomes)>(new CommandDefinition(
            @"SELECT c.code, c.title, c.credits, c.requirement_type, s.text_content, c.description, c.outcomes
              FROM dbo.catalog_courses c
              LEFT JOIN dbo.bu_syllabi s ON s.institution_id = c.institution_id AND s.course_code = c.code AND s.is_current = 1
              WHERE c.institution_id = 'BU' ORDER BY c.code", cancellationToken: ct));
        return rows.Select(r => new BuCorpusEntry(r.Code, r.Title, r.Credits,
            r.Syllabus ?? $"{r.Description} {r.Outcomes}".Trim(), buOnlyMarker.Length > 0 && (r.Req ?? "").Contains(buOnlyMarker, StringComparison.OrdinalIgnoreCase), r.Syllabus is not null)).ToList();
    }

    // Changes whenever any BU syllabus changes: a stored recommendation made against an older catalogue is not reused (task 5.6).
    public async Task<string> GetCatalogVersionAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        var shas = await conn.QueryAsync<string>(new CommandDefinition(
            "SELECT course_code + ':' + sha256 FROM dbo.bu_syllabi WHERE is_current = 1 ORDER BY course_code", cancellationToken: ct));
        return FileHash.Sha256Hex(Encoding.UTF8.GetBytes(string.Join('|', shas)))[..16];
    }

    public sealed record BuSyllabusFile(string CourseCode, string? Term, string? Version, string FileName, byte[] Pdf);

    // The current official syllabus files of some BU courses (to attach to an evaluator packet, and to label where the text came from).
    public async Task<IReadOnlyList<BuSyllabusFile>> GetCurrentFilesAsync(IEnumerable<string> courseCodes, CancellationToken ct = default)
    {
        var codes = courseCodes.Distinct().ToArray();
        if (codes.Length == 0) return [];
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<BuSyllabusFile>(new CommandDefinition(
            @"SELECT course_code AS CourseCode, term AS Term, version AS Version, file_name AS FileName, pdf AS Pdf
              FROM dbo.bu_syllabi WHERE institution_id = 'BU' AND is_current = 1 AND course_code IN @codes", new { codes }, cancellationToken: ct))).ToList();
    }

    // Re-reading the stored text (no files needed): used to refresh the description of every current syllabus after the header parser improved.
    public async Task<IReadOnlyList<(string Code, string Text)>> GetAllCurrentTextAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<(string Code, string Text)>(new CommandDefinition(
            "SELECT course_code, text_content FROM dbo.bu_syllabi WHERE institution_id = 'BU' AND is_current = 1 ORDER BY course_code", cancellationToken: ct))).ToList();
    }

    public async Task<bool> UpdateHeaderAsync(string courseCode, string? term, string? version, string? title, decimal? units, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteAsync(new CommandDefinition(
            @"UPDATE dbo.bu_syllabi SET term = @term, version = @version, title = @title, units = @units
              WHERE institution_id = 'BU' AND course_code = @courseCode AND is_current = 1 AND (ISNULL(term,'') <> ISNULL(@term,'') OR ISNULL(version,'') <> ISNULL(@version,'') OR ISNULL(title,'') <> ISNULL(@title,'') OR ISNULL(units,-1) <> ISNULL(@units,-1))",
            new { courseCode, term, version, title, units }, cancellationToken: ct)) > 0;
    }
}

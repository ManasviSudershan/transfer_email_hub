using System.Text.Json;
using ClosedXML.Excel;
using Dapper;

namespace TransferAgent.Data;

public sealed record LoadSummary(int Programs, int BuCourses, int NeuCourses, int NyuCourses, int Suggested, IReadOnlyList<string> LowConfidence, int Described, int OutcomesApplied);

public sealed class WorkbookLoader(ISqlConnectionFactory factory, SchemaMigrator schema)
{
    private static readonly (string Id, string Name, string Sheet, string Url)[] Institutions =
    [
        ("BU", "Boston University", "BU Courses", "https://www.bu.edu/academics/"),
        ("NEU", "Northeastern University", "Northeastern Courses", "https://catalog.northeastern.edu/"),
        ("NYU", "New York University", "NYU Courses", "https://bulletins.nyu.edu/"),
    ];

    public async Task<LoadSummary> LoadAsync(string workbookPath, CancellationToken ct = default)
    {
        await schema.ApplyAsync(ct);

        using var wb = new XLWorkbook(workbookPath);
        var programs = ReadPrograms(wb.Worksheet("Programs"));
        var courses = Institutions.ToDictionary(i => i.Id, i => ReadCourses(wb.Worksheet(i.Sheet), i.Id));
        var suggested = ReadSuggested(wb.Worksheet("Course Match"));

        await using var conn = await factory.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var t = (Microsoft.Data.SqlClient.SqlTransaction)tx;

        await conn.ExecuteAsync("DELETE FROM dbo.equivalency_suggested; DELETE FROM dbo.programs;", transaction: t);

        foreach (var i in Institutions)
            await conn.ExecuteAsync(
                @"IF NOT EXISTS (SELECT 1 FROM dbo.institutions WHERE institution_id = @Id)
                    INSERT dbo.institutions (institution_id, name, calendar, catalogue_url, profile_status)
                    VALUES (@Id, @Name, 'semester', @Url, 'verified')", new { i.Id, i.Name, i.Url }, t);

        await conn.ExecuteAsync(
            @"INSERT dbo.programs (program_area, bu_program, bu_school, bu_degree, bu_key_rules, bu_source_url, peer_programs, program_match, notes)
              VALUES (@ProgramArea, @BuProgram, @BuSchool, @BuDegree, @BuKeyRules, @BuSourceUrl, @PeerPrograms, @ProgramMatch, @Notes)", programs, t);

        foreach (var list in courses.Values)
            await conn.ExecuteAsync(
                @"MERGE dbo.catalog_courses AS t
                  USING (SELECT @InstitutionId AS institution_id, @Code AS code) AS s
                     ON t.institution_id = s.institution_id AND t.code = s.code
                  WHEN MATCHED THEN UPDATE SET title = @Title, program = @Program, requirement_type = @RequirementType,
                       credits = @Credits, verified = @Verified, notes = @Notes, source_url = @SourceUrl
                  WHEN NOT MATCHED THEN INSERT (institution_id, code, title, program, requirement_type, credits, verified, notes, source_url)
                       VALUES (@InstitutionId, @Code, @Title, @Program, @RequirementType, @Credits, @Verified, @Notes, @SourceUrl);", list, t);

        await conn.ExecuteAsync(
            @"INSERT dbo.equivalency_suggested (institution_id, code, bu_course, match_level, notes)
              VALUES (@InstitutionId, @Code, @BuCourse, @MatchLevel, @Notes)", suggested, t);

        await tx.CommitAsync(ct);
        var low = (await conn.QueryAsync<string>(
            "SELECT institution_id + ' ' + code FROM dbo.catalog_courses WHERE low_confidence = 1 ORDER BY institution_id, code")).ToList();
        var described = await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM dbo.catalog_courses WHERE institution_id = 'BU' AND description IS NOT NULL");
        var withOutcomes = await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM dbo.catalog_courses WHERE institution_id = 'BU' AND outcomes IS NOT NULL");
        return new LoadSummary(programs.Count, courses["BU"].Count, courses["NEU"].Count, courses["NYU"].Count, suggested.Count, low, described, withOutcomes);
    }

    private static List<object> ReadPrograms(IXLWorksheet ws)
    {
        var rows = new List<object>();
        foreach (var r in ws.RowsUsed().Skip(1))
        {
            var area = Text(r.Cell(1));
            if (area is null) continue;
            var peers = new[]
            {
                new { institution = "NEU", program = Text(r.Cell(7)), school = Text(r.Cell(8)), degree = Text(r.Cell(9)), requirements = Text(r.Cell(10)), source = Text(r.Cell(11)) },
                new { institution = "NYU", program = Text(r.Cell(12)), school = Text(r.Cell(13)), degree = Text(r.Cell(14)), requirements = Text(r.Cell(15)), source = Text(r.Cell(16)) },
            };
            rows.Add(new
            {
                ProgramArea = area, BuProgram = Text(r.Cell(2)), BuSchool = Text(r.Cell(3)), BuDegree = Text(r.Cell(4)),
                BuKeyRules = Text(r.Cell(5)), BuSourceUrl = Text(r.Cell(6)), PeerPrograms = JsonSerializer.Serialize(peers),
                ProgramMatch = Text(r.Cell(17)), Notes = Text(r.Cell(18)),
            });
        }
        return rows;
    }

    private static List<object> ReadCourses(IXLWorksheet ws, string institutionId)
    {
        var rows = new List<object>();
        foreach (var r in ws.RowsUsed().Skip(1))
        {
            var code = Text(r.Cell(1));
            var title = Text(r.Cell(2));
            if (code is null || title is null) continue;
            rows.Add(new
            {
                InstitutionId = institutionId, Code = code, Title = title, Program = Text(r.Cell(3)),
                RequirementType = Text(r.Cell(4)), Credits = Number(r.Cell(5)), Verified = Text(r.Cell(6)),
                Notes = Text(r.Cell(7)), SourceUrl = Text(r.Cell(8)),
            });
        }
        return rows;
    }

    private static List<object> ReadSuggested(IXLWorksheet ws)
    {
        var rows = new List<object>();
        foreach (var r in ws.RowsUsed().Skip(1))
        {
            var bu = Text(r.Cell(1));
            if (bu is null || Text(r.Cell(2)) is null) continue; // skips the footnote row
            var notes = Text(r.Cell(13));
            rows.Add(new { InstitutionId = "NEU", Code = Text(r.Cell(5)), BuCourse = bu, MatchLevel = Text(r.Cell(8)), Notes = notes });
            rows.Add(new { InstitutionId = "NYU", Code = Text(r.Cell(9)), BuCourse = bu, MatchLevel = Text(r.Cell(12)), Notes = notes });
        }
        return rows;
    }

    // Formula cells (titles/credits pulled by formula in Course Match) are read from the cached value.
    private static XLCellValue Raw(IXLCell c) => c.HasFormula ? c.CachedValue : c.Value;

    private static string? Text(IXLCell c)
    {
        var v = Raw(c);
        if (v.IsBlank) return null;
        var s = v.ToString().Trim();
        return s is "" or "-" or "–" or "—" ? null : s;
    }

    private static decimal? Number(IXLCell c)
    {
        var v = Raw(c);
        if (v.IsNumber) return (decimal)v.GetNumber();
        return decimal.TryParse(Text(c), out var d) ? d : null;
    }
}

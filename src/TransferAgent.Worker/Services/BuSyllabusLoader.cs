using TransferAgent.Agents.Documents;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Files;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// Task 1.10: fills the simulated BU syllabus store (Azure SQL table bu_syllabi) from a folder of BU syllabus PDFs named like CAS_CS_112_Syllabus.pdf.
// Each file is matched to a BU catalog course by its name, read (text layer), cross-checked against the catalog and the syllabus's own first page,
// and stored with its bytes, extracted text, term, version and hash. Running it again changes nothing for a file that has not changed; a changed
// file becomes the new current version and the old one stays as history. A file that is not for a BU catalog course is skipped and reported.
public sealed class BuSyllabusLoader(BuSyllabusRepository syllabi, CatalogRepository catalog)
{
    public const string BuId = "BU";

    public async Task<string> LoadAsync(string folder, CancellationToken ct = default)
    {
        var lines = new List<string>();
        var titles = await catalog.GetBuTitlesAsync(ct);
        var credits = await catalog.GetBuCatalogAsync(ct);
        var byCode = credits.ToDictionary(c => CourseCode.Normalise(c.Code), c => c);
        int added = 0, unchanged = 0, versions = 0, skipped = 0, warned = 0;
        var seen = new HashSet<string>();

        foreach (var path in Directory.EnumerateFiles(folder, "*.pdf").OrderBy(p => p, StringComparer.OrdinalIgnoreCase))
        {
            var name = Path.GetFileName(path);
            var code = BuSyllabusInfo.CodeFromFileName(name);
            if (code is null) { lines.Add($"  skip   {name}: the name is not a BU course syllabus name (like CAS_CS_112_Syllabus.pdf)"); skipped++; continue; }
            if (!byCode.TryGetValue(CourseCode.Normalise(code), out var course)) { lines.Add($"  skip   {name}: {code} is not in the BU catalog"); skipped++; continue; }

            var bytes = await File.ReadAllBytesAsync(path, ct);
            var text = await PdfTextExtractor.ExtractAsync(bytes, ct);
            if (!text.Success || text.LooksScanned || text.CharCount < 500) { lines.Add($"  skip   {name}: no readable text layer ({text.Error ?? "too little text"})"); skipped++; continue; }

            var head = BuSyllabusInfo.ParseHeader(text.Text);
            var notes = new List<string>();
            if (head.Code is not null && head.Code != CourseCode.Normalise(code)) notes.Add($"the first page says {head.Code}, the file name says {code}");
            if (head.Title is not null && !string.Equals(head.Title, titles.GetValueOrDefault(course.Code) ?? head.Title, StringComparison.OrdinalIgnoreCase))
                notes.Add($"title \"{head.Title}\" differs from the catalog \"{titles[course.Code]}\"");
            if (head.Units is not null && course.Credits is not null && head.Units != course.Credits) notes.Add($"{head.Units:0.##} units on the syllabus, {course.Credits:0.##} in the catalog");
            if (head.Term is null) notes.Add("no term found on the first page");

            var result = await syllabi.UpsertAsync(new BuSyllabusRow(BuId, course.Code, head.Term, head.Version, head.Title, head.Units, name, bytes.Length,
                FileHash.Sha256Hex(bytes), text.PageCount, text.Text, bytes), ct);
            seen.Add(course.Code);
            switch (result) { case SyllabusLoad.Added: added++; break; case SyllabusLoad.Unchanged: unchanged++; break; default: versions++; break; }
            if (notes.Count > 0) warned++;
            lines.Add($"  {result,-9} {course.Code,-11} {head.Term ?? "?"} v{head.Version ?? "?"}  {text.PageCount} pages  {bytes.Length / 1024} KB{(notes.Count > 0 ? "   CHECK: " + string.Join("; ", notes) : "")}");
        }

        var coverage = await syllabi.GetCoverageAsync(BuId, ct);
        var missing = coverage.Where(c => c.Term is null && c.Version is null && c.LastUpdated is null).Select(c => c.Code).ToList();
        lines.Add("");
        lines.Add($"{added} added, {unchanged} unchanged, {versions} new version(s), {skipped} skipped, {warned} with something to check.");
        lines.Add($"BU courses with a current syllabus: {coverage.Count - missing.Count} of {coverage.Count}." + (missing.Count > 0 ? $" Missing: {string.Join(", ", missing)}." : " Every BU catalog course is covered."));
        return string.Join(Environment.NewLine, lines);
    }

    // Re-reads term, version, title and units from the text already stored (the PDF files are not needed).
    public async Task<string> RefreshAsync(CancellationToken ct = default)
    {
        var changed = 0;
        var all = await syllabi.GetAllCurrentTextAsync(ct);
        foreach (var (code, text) in all)
        {
            var h = BuSyllabusInfo.ParseHeader(text);
            if (await syllabi.UpdateHeaderAsync(code, h.Term, h.Version, h.Title, h.Units, ct)) changed++;
        }
        return $"{changed} of {all.Count} syllabus description(s) updated from the stored text.";
    }

    public async Task<string> CoverageAsync(CancellationToken ct = default)
    {
        var rows = await syllabi.GetCoverageAsync(BuId, ct);
        var lines = rows.Select(r => $"  {r.Code,-11} {(r.LastUpdated is null ? "MISSING" : $"{r.Term} v{r.Version}, {r.Versions} version(s)"),-34} {r.Title}").ToList();
        lines.Add($"{rows.Count(r => r.LastUpdated is not null)} of {rows.Count} BU courses have a current syllabus.");
        return string.Join(Environment.NewLine, lines);
    }
}

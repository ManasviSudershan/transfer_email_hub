using System.Text.Json;
using TransferAgent.Agents.Documents;
using TransferAgent.Core.Files;
using TransferAgent.Core.Formats;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// Evaluation of the format memory against Azure SQL and gpt-4o (13 parser calls). It re-learns the six SYNTHETIC schools from scratch,
// so it first removes whatever was remembered for exactly those schools and removes it again at the end. Other schools are untouched.
public static class FormatEval
{
    private static readonly string[] Schools =
    [
        "Lakeshore Community College", "Harbor College", "Northfield State University",
        "Thornbury University", "Technische Hochschule Rheinfeld", "Cedar Valley University",
    ];

    private static readonly (string File, string School)[] Documents =
    [
        ("Lakeshore_CC_Transcript_Jordan_Lee.pdf", Schools[0]),
        ("Harbor_College_Transcript_Jordan_Lee.pdf", Schools[1]),
        ("Northfield_State_Transcript_Riley_Parker.pdf", Schools[2]),
        ("Thornbury_University_Transcript_Amelia_Whitcombe.pdf", Schools[3]),
        ("TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", Schools[4]),
        ("Cedar_Valley_Transcript_Marcus_Okoye.pdf", Schools[5]),
    ];

    public static async Task<bool> RunAsync(FormatMemory memory, FormatRepository repo, string transcriptsDir, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}");
            if (!ok) failures++;
        }
        static string N(string? s) => FormatMatcher.Normalize(s);
        async Task<List<StoredFormat>> Mine() => (await repo.GetAllAsync(ct)).Where(f => Schools.Any(s => N(s) == N(f.InstitutionName))).ToList();
        async Task<string> Text(string file) => PdfTextExtractor.Extract(await File.ReadAllBytesAsync(Path.Combine(transcriptsDir, file), ct)).Text;
        async Task<string> Sha(string file) => FileHash.Sha256Hex(await File.ReadAllBytesAsync(Path.Combine(transcriptsDir, file), ct));

        await repo.DeleteForInstitutionsAsync(Schools, ct);
        try
        {
            // ---- 1. six different layouts, none seen before: each is learned and stored ----
            Console.WriteLine("-- 1. six new layouts are learned");
            var learned = new Dictionary<string, MemoryResult>();
            foreach (var (file, school) in Documents) learned[file] = await memory.ParseAsync(await Text(file), await Sha(file), ct);

            var stored = await Mine();
            Check(learned.Values.All(r => r.Kind == FormatKind.New), "every layout is reported as NEW", string.Join(", ", learned.Select(kv => $"{kv.Value.Kind}")));
            Check(stored.Count == 6, "six formats are now remembered in Azure SQL", $"{stored.Count} stored");
            Check(stored.Select(f => f.Fingerprint).Distinct().Count() == 6, "each has its own fingerprint");
            Check(stored.Select(f => f.InstitutionId).Distinct().Count() == 6, "each school got its own institution row");
            Check(stored.All(f => f.Status == FormatStatus.Unverified), "all start unverified (staff confirm them once)");
            Check(stored.All(f => f.Signature.ColumnHeaders.Count >= FormatMatcher.MinHeaders), "each remembers at least three column headings",
                string.Join(" // ", stored.Select(f => $"{f.Label}: {string.Join("|", f.Signature.ColumnHeaders)}")));

            // no student data may be stored, only the template
            var forbidden = new List<string> { "Jordan", "Riley", "Amelia", "Lukas", "Marcus", "Parker", "Whitcombe", "Brandt", "Okoye", "Lee,",
                "LCC0048213", "04417823", "230-418-77", "4471920", "1000-5521-88", "H-26-114597" };
            foreach (var key in new[] { "Case_A_expected.json", "Case_C_expected.json", "Case_D_expected.json", "Case_E_expected.json", "Case_F_expected.json" })
            {
                var root = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(transcriptsDir, key), ct)).RootElement;
                var courses = root.ValueKind == JsonValueKind.Array
                    ? root.EnumerateArray().SelectMany(i => i.GetProperty("terms").EnumerateArray()).SelectMany(t => t.GetProperty("courses").EnumerateArray())
                    : root.GetProperty("courses").EnumerateArray();
                forbidden.AddRange(courses.Select(c => c.GetProperty("title").GetString()!));
            }
            var json = JsonSerializer.Serialize(stored.Select(f => f.Signature));
            var leaks = forbidden.Where(x => json.Contains(x, StringComparison.OrdinalIgnoreCase)).ToList();
            Check(leaks.Count == 0, "the stored templates contain no student names, ids or course titles", leaks.Count == 0 ? null : string.Join(", ", leaks));

            // ---- 2. the same documents again: recognised, not duplicated ----
            Console.WriteLine("-- 2. the same layouts are recognised");
            var again = new List<(string File, MemoryResult Result)>();
            foreach (var file in new[] { Documents[0].File, Documents[3].File, Documents[5].File })
                again.Add((file, await memory.ParseAsync(await Text(file), await Sha(file), ct)));
            var afterTwo = await Mine();
            Check(again.All(a => a.Result.Kind == FormatKind.Known), "all three are reported as KNOWN", string.Join(", ", again.Select(a => a.Result.Kind)));
            Check(again.All(a => a.Result.Format!.FormatId == learned[a.File].Format!.FormatId), "each maps to the format learned in step 1");
            Check(afterTwo.Count == 6, "nothing was duplicated", $"{afterTwo.Count} stored");
            Check(afterTwo.Where(f => again.Any(a => a.Result.Format!.FormatId == f.FormatId)).All(f => f.TimesSeen == 2), "the seen-counter went from 1 to 2");
            Check(again.All(a => !a.Result.Report.NeedsReview), "known formats parse as cleanly as before (hints did no harm)");

            // ---- 3. a different student, same registrar template ----
            Console.WriteLine("-- 3. a different student's document, same template");
            var other = (await Text(Documents[0].File)).Replace("Jordan A. Lee", "Priya K. Nair").Replace("LCC0048213", "LCC0077123")
                .Replace("Calculus I", "Statistics I").Replace("Data Structures", "Operating Systems");
            var r3 = await memory.ParseAsync(other, null, ct);
            Check(r3.Kind == FormatKind.Known && r3.Format!.FormatId == learned[Documents[0].File].Format!.FormatId, "recognised as the same format without knowing the student", $"{r3.Kind} {r3.Format?.Label}");

            // ---- 4. same school, redesigned template ----
            Console.WriteLine("-- 4. the same school with a redesigned template");
            var redesigned = (await Text(Documents[0].File)).Replace("CREDITS", "UNITS").Replace("GRADE PTS", "POINTS").Replace("QUAL PTS", "QP").Replace("COURSE", "SUBJECT").Replace("TITLE", "DESCRIPTION");
            var before = await Mine();
            var r4 = await memory.ParseAsync(redesigned, null, ct);
            var after4 = await Mine();
            Check(r4.Kind == FormatKind.New, "a redesigned template is NEW, not forced onto the old one", $"{r4.Kind} {r4.Format?.Label}");
            Check(after4.Count == before.Count + 1, "one more format is remembered", $"{after4.Count}");
            Check(r4.Format?.InstitutionId == learned[Documents[0].File].Format!.InstitutionId, "...under the SAME institution row (the school was already known)");

            // ---- 5. a remembered calendar is trusted only once staff have verified it ----
            Console.WriteLine("-- 5. calendar trust");
            var silent = (await Text(Documents[1].File)).Replace("Quarter", "Term").Replace("QUARTER", "TERM").Replace("quarter", "term").Replace("QTR UNITS", "UNITS");
            var harbor = learned[Documents[1].File].Format!;
            var r5a = await memory.ParseAsync(silent, null, ct);
            Check(r5a.Kind == FormatKind.Known && r5a.Format!.FormatId == harbor.FormatId, "the Harbor template is still recognised when the word 'quarter' is gone", $"{r5a.Kind}");
            Check(r5a.EffectiveCalendar == r5a.Outcome.Transcript.Calendar, "unverified: only what the document says counts, the remembered calendar is not used", $"parsed {r5a.Outcome.Transcript.Calendar}, effective {r5a.EffectiveCalendar}");
            await repo.SetStatusAsync(harbor.FormatId, FormatStatus.Verified, "quarter", "format-test", ct);
            var r5b = await memory.ParseAsync(silent, null, ct);
            Check(r5b.EffectiveCalendar == "quarter", "after staff verify the format, a silent document is read as quarter", $"parsed {r5b.Outcome.Transcript.Calendar}, effective {r5b.EffectiveCalendar}");
        }
        finally
        {
            await repo.DeleteForInstitutionsAsync(Schools, ct);
        }

        Console.WriteLine(failures == 0 ? "ALL PASS (the six synthetic schools were removed again)" : $"{failures} FAILED (the six synthetic schools were removed again)");
        return failures == 0;
    }
}

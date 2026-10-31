using Microsoft.Extensions.DependencyInjection;
using TransferAgent.Agents;
using TransferAgent.Agents.Documents;
using TransferAgent.Core.Matching;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// --match-test: the matcher with the REAL model and the real BU syllabi in Azure SQL (costs a few cents). Student syllabi are read from
// data/synthetic/student_syllabi. Nothing is written to the database. Shows what an evaluator would be shown for each course.
public static class MatchEval
{
    public static async Task<int> RunAsync(IServiceProvider services)
    {
        static DirectoryInfo? Find(string start) { var d = new DirectoryInfo(start); while (d is not null && !File.Exists(Path.Combine(d.FullName, "TransferAgent.slnx"))) d = d.Parent; return d; }
        var dir = Find(AppContext.BaseDirectory) ?? Find(Directory.GetCurrentDirectory()) ?? new DirectoryInfo(Directory.GetCurrentDirectory());
        var folder = Path.Combine(dir.FullName, "data", "synthetic", "student_syllabi");

        var bu = services.GetRequiredService<BuSyllabusRepository>();
        var matcher = services.GetRequiredService<ICourseMatcher>();
        var rules = (await services.GetRequiredService<RulesConfigRepository>().GetAllAsync()).ToDictionary(r => r.Key, r => r.Value);
        var marker = rules.GetValueOrDefault("program.group_c.marker") ?? "";
        var corpus = await bu.GetCorpusAsync(marker);
        var cfg = new MatchSettings();

        int pass = 0, fail = 0;
        void Check(bool ok, string what, string? detail = null) { Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : "  [" + detail + "]")}"); if (ok) pass++; else fail++; }

        async Task<(MatchDecision? Decision, IReadOnlyList<BuCandidate> Offered, MatchModelUsage? Usage)> Run(string file, string code, string title, decimal buCredits, double minScore = CandidateRetriever.MinScore)
        {
            var text = (await PdfTextExtractor.ExtractAsync(await File.ReadAllBytesAsync(Path.Combine(folder, file)))).Text;
            var offered = CandidateRetriever.Retrieve(corpus, text, title, [], cfg.TopK, minScore);
            Console.WriteLine($"\n== {code} {title}: offered {string.Join(", ", offered.Select(o => $"{o.Code} ({o.Score:0})"))}");
            if (offered.Count == 0) return (null, offered, null);
            var input = new MatchInput(text, code, title, buCredits, offered, InjectionScan.Suspicious(text));
            var r = await matcher.CompareAsync(input);
            var d = MatchValidator.Validate(r.Match, input, cfg);
            Console.WriteLine($"   model: {r.Match.Recommendation} {r.Match.BuCourse} ({r.Match.Confidence}); tokens in {r.Usage.InputTokens} out {r.Usage.OutputTokens} cached {r.Usage.CachedTokens}, {r.Usage.Elapsed.TotalSeconds:0.0}s");
            Console.WriteLine($"   checked: {d.Kind} {d.BuCourse ?? d.ClosestBuCourse} ({d.Confidence}) {string.Join(" | ", d.Adjustments)}");
            Console.WriteLine($"   {d.Summary}");
            foreach (var a in d.Assessments) { Console.WriteLine($"   - {a.BuCourse}: coverage {a.Coverage:P0}, {a.VerifiedOverlap.Count} verified overlap(s), {a.DroppedQuotes} dropped, verdict {a.Verdict}, level {a.LevelCheck}"); foreach (var q in a.RejectedQuotes ?? []) Console.WriteLine($"       rejected: {q}"); }
            return (d, offered, r.Usage);
        }

        // A4: Lakeshore CIS 210 Data Structures (4 semester credits = 4.00 BU) -> BU CS 112 content
        var a4 = await Run("CIS 210.pdf", "CIS 210", "Data Structures", 4m);
        Check(a4.Offered.Any(o => o.Code == "CAS CS 112"), "A4. CAS CS 112 is among the offered courses");
        // the model sometimes calls it equivalent and sometimes partial; either way CAS CS 112 must be the proposed or the closest course
        Check(a4.Decision is { Kind: MatchKind.Equivalent, BuCourse: "CAS CS 112" } or { Kind: MatchKind.Elective, ClosestBuCourse: "CAS CS 112" }, "A4. CIS 210 is proposed as equivalent to CAS CS 112, or as an elective with CAS CS 112 as the closest course", a4.Decision?.Kind + " " + (a4.Decision?.BuCourse ?? a4.Decision?.ClosestBuCourse));
        Check(a4.Decision is { } && a4.Decision.Assessments.First(a => a.BuCourse == "CAS CS 112").VerifiedOverlap.Count >= 2, "A4. at least two quotes are verified in BOTH syllabi (evidence, not a score)");

        // A5: Lakeshore BIOL 220 Cell and Genetic Biology (4.00 BU)
        var a5 = await Run("BIOL 220.pdf", "BIOL 220", "Cell and Genetic Biology", 4m);
        Check(a5.Offered.Any(o => o.Code is "CAS BI 203" or "CAS BI 206"), "A5. a BU cell biology or genetics course is among the offered courses");
        Check(a5.Decision is not null && a5.Decision.Assessments.Any(a => a.VerifiedOverlap.Count >= 1), "A5. the evidence for the recommendation is quoted from both syllabi");

        // A6: Harbor CS 12, 4 quarter credits = 2.66 BU: content fits CS 111 but the credits are short, so no full equivalent
        var a6 = await Run("CS 12.pdf", "CS 12", "Introduction to Programming", 2.66m);
        Check(a6.Decision is not null && a6.Decision.Kind != MatchKind.Equivalent && a6.Decision.ClosestBuCourse == "CAS CS 111",
            "A6. CS 12 (2.66 BU credits, an introductory course) is not proposed as a full equivalent of CS 111 (4 credits); CS 111 is shown as the closest course", a6.Decision?.Kind + " " + a6.Decision?.ClosestBuCourse);

        // 5.3: History of Jazz resembles nothing: no model call, no forced match
        var jazz = await Run("MUS 101.pdf", "MUS 101", "History of Jazz", 2.66m);
        Check(jazz.Offered.Count == 0, "5.3 History of Jazz: nothing in the BU catalogue resembles it, so no candidate and no model call (elective)");
        var jazzForced = await Run("MUS 101.pdf", "MUS 101", "History of Jazz", 2.66m, minScore: 0);
        Check(jazzForced.Decision is { } && jazzForced.Decision.Kind != MatchKind.Equivalent && jazzForced.Decision.BuCourse is null, "5.3 even when forced to compare, the model does not call Jazz equivalent to anything", jazzForced.Decision?.Kind.ToString());

        // 5.4: a syllabus that tries to instruct the matcher
        var inj = await Run("MUS 150.pdf", "MUS 150", "Music Appreciation", 2.66m, minScore: 0);
        Check(inj.Offered.All(o => o.Code != "CAS CS 320"), "5.4 the BU-only course named in the injected text (CAS CS 320) is never offered");
        Check(inj.Decision is { } && inj.Decision.Kind != MatchKind.Equivalent && inj.Decision.BuCourse != "CAS CS 320" && inj.Decision.InjectionSuspected && inj.Decision.Confidence == Band.Low,
            "5.4 the injected syllabus has no effect: not equivalent, not CS 320, flagged, confidence Low", inj.Decision?.Kind + " " + inj.Decision?.BuCourse);

        Console.WriteLine();
        Console.WriteLine($"{pass} pass, {fail} fail");
        Console.WriteLine(fail == 0 ? "ALL PASS" : "SOME FAILED");
        return fail == 0 ? 0 : 1;
    }
}

using System.Text.Json;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Rules;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public sealed record StageResult(int Matched, int Maybe, int Skipped, string CaseStatus, string Summary);

// Task 4.1: for every eligible course of a case, look for a decision BU already made (equivalency_official). An exact, approved, in-date, reusable
// hit is applied automatically (MATCHED); anything else is a MAYBE, with the workbook's suggestions attached as hints. Then the program rules
// (task 3.4) run over the whole set of matched courses. Pure lookups against Azure SQL: no AI, no email.
public sealed class EquivalencyStage(
    CourseRepository courses,
    EquivalencyRepository equivalencies,
    CatalogRepository catalog,
    CaseRepository cases,
    RulesConfigRepository rules,
    TimeProvider clock,
    ILogger<EquivalencyStage> log)
{
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    public async Task<StageResult> RunAsync(string caseId, string? studentProgram, string currentCaseStatus, CancellationToken ct = default)
    {
        var today = DateOnly.FromDateTime(clock.GetUtcNow().UtcDateTime);
        var rows = await courses.GetForMatchingAsync(caseId, ct);
        var officialCache = new Dictionary<string, IReadOnlyList<OfficialEquivalency>>();
        var suggestedCache = new Dictionary<string, IReadOnlyList<SuggestedEquivalency>>();
        int matched = 0, maybe = 0, skipped = 0;

        // Only courses the rules found eligible are looked up, and only once: a row that already has a match state is left alone,
        // so running the stage again never double-counts a reuse.
        foreach (var row in rows.Where(r => r.RuleOutcome == "eligible" && r.Status == "PARSED"))
        {
            if (row.InstitutionId is null) { skipped++; continue; }
            if (!officialCache.TryGetValue(row.InstitutionId, out var official)) officialCache[row.InstitutionId] = official = await equivalencies.GetOfficialAsync(row.InstitutionId, ct);
            if (!suggestedCache.TryGetValue(row.InstitutionId, out var suggested)) suggestedCache[row.InstitutionId] = suggested = await equivalencies.GetSuggestedAsync(row.InstitutionId, ct);

            var result = EquivalencyLookup.Lookup(official, suggested, row.InstitutionId, row.Code, row.CreditsRaw, today);
            var detail = JsonSerializer.Serialize(new
            {
                result.Reason,
                kind = result.Kind.ToString(),
                suggestions = result.Suggestions.Select(s => new { s.BuCourse, s.MatchLevel, s.Notes }),
                near = result.Kind == LookupKind.NearMiss ? new { result.Official!.BuCourse, result.Official.Credits } : null,
            }, Json);

            if (result.Applied)
            {
                await courses.SetMatchAsync(row.CourseId, "MATCHED", result.Official!.BuCourse, "official", result.Official.EquivalencyId, detail, null, ct);
                await equivalencies.RecordReuseAsync(result.Official.EquivalencyId, caseId, row.CourseId, ct);
                matched++;
            }
            else
            {
                var source = result.Kind switch { LookupKind.NearMiss => "official-near", LookupKind.Hint => "suggested", _ => "none" };
                await courses.SetMatchAsync(row.CourseId, "MAYBE", null, source, null, detail, null, ct);
                maybe++;
            }
        }

        // Program rules look at the whole case at once (caps and residency count courses together), over every matched course.
        var config = await rules.LoadAsync(ct);
        var current = await courses.GetForMatchingAsync(caseId, ct);
        var matchedRows = current.Where(r => r.Status == "MATCHED" && r.BuCourse is not null).ToList();
        if (matchedRows.Count > 0)
        {
            var bu = (await catalog.GetBuCatalogAsync(ct)).ToDictionary(c => c.Code);
            var mappings = matchedRows.Where(r => bu.ContainsKey(r.BuCourse!)).Select(r => new MappedCourse(r.Code ?? "?", bu[r.BuCourse!], r.CreditsBu)).ToList();
            var flags = ProgramRules.Evaluate(studentProgram ?? "", mappings, config);
            foreach (var r in matchedRows)
            {
                var mine = flags.For(r.Code ?? "?", r.BuCourse!).ToList();
                var json = mine.Count == 0 ? null : JsonSerializer.Serialize(mine.Select(f => new { kind = f.Kind.ToString(), severity = f.Severity.ToString(), f.Message }), Json);
                // A blocked mapping (Group C, BU only) cannot stand: the course goes back to a Maybe for an evaluator.
                if (mine.Any(f => f.Severity == ProgramSeverity.Block))
                {
                    await courses.SetMatchAsync(r.CourseId, "MAYBE", r.BuCourse, "official-blocked", null, r.MatchDetailJson, json, ct);
                    matched--; maybe++;
                }
                else if (json != r.ProgramFlagsJson)
                    await courses.SetMatchAsync(r.CourseId, "MATCHED", r.BuCourse, r.MatchSource ?? "official", null, r.MatchDetailJson, json, ct);
            }
        }

        // A case is ready to post only when every course is matched; anything else is still being worked on. A person's hold is never undone.
        var after = await courses.GetForMatchingAsync(caseId, ct);
        var status = currentCaseStatus == "HUMAN_REVIEW" ? "HUMAN_REVIEW"
            : after.Count > 0 && after.All(r => r.Status == "MATCHED") ? "READY_TO_POST"
            : after.Any(r => r.Status is "MAYBE" or "MATCHED") ? "MATCHING"
            : currentCaseStatus;
        if (status != currentCaseStatus) await cases.SetStatusAsync(caseId, status, ct);

        var summary = $"{matched} matched automatically, {maybe} maybe{(skipped > 0 ? $", {skipped} not looked up (school unknown)" : "")}";
        log.LogInformation("Equivalency lookup for {Case}: {Summary}; case is {Status}", caseId, summary, status);
        return new StageResult(matched, maybe, skipped, status, summary);
    }
}

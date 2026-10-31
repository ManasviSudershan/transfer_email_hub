using System.Text;
using System.Text.Json;
using TransferAgent.Agents;
using TransferAgent.Agents.Documents;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Files;
using TransferAgent.Core.Matching;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public sealed record MatchRunResult(int Matched, int FromCache, int ModelCalls, int NeedsReading, string Summary);

// Phase 5: for every course whose syllabus has arrived (SYLLABUS_RECEIVED), find the BU courses it most resembles in the official BU syllabi (5.1, 5.9),
// let the model compare them with quoted evidence (5.2), check the answer in code (5.3, 5.4), reuse an earlier answer for the same syllabus (5.6), and
// store a recommendation for the evaluator. The course becomes MATCH_PROPOSED. Nothing is decided here: a person approves (phase 6).
public sealed class MatchingStage(
    CourseRepository courses,
    SyllabusRequestRepository requests,
    DocumentRepository documents,
    IFileStore files,
    BuSyllabusRepository bu,
    EquivalencyRepository equivalencies,
    RulesConfigRepository rules,
    MatchRepository matches,
    CaseRepository cases,
    ICourseMatcher matcher,
    ILogger<MatchingStage> log,
    LlmUsageRepository? usageLog = null)
{
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower, PropertyNameCaseInsensitive = true };

    // Every case that has a syllabus waiting for a recommendation (the periodic sweep).
    // onlyCases limits the sweep to those cases (used by tests, which must never touch a real student's case).
    public async Task<string> RunPendingAsync(CancellationToken ct = default, IReadOnlyCollection<string>? onlyCases = null)
    {
        var done = new List<string>();
        foreach (var caseId in (await requests.GetCasesWithUnmatchedAsync(ct)).Where(c => onlyCases is null || onlyCases.Contains(c))) done.Add($"{caseId}: {(await RunForCaseAsync(caseId, ct)).Summary}");
        return done.Count == 0 ? "nothing waiting for a recommendation" : string.Join("; ", done);
    }

    public async Task<MatchRunResult> RunForCaseAsync(string caseId, CancellationToken ct = default)
    {
        var rows = (await courses.GetForMatchingAsync(caseId, ct)).Where(r => r.Status == "SYLLABUS_RECEIVED").ToList();
        if (rows.Count == 0) return new(0, 0, 0, 0, "no course is waiting for a recommendation");

        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
        decimal Dec(string k, decimal d) => settings.TryGetValue(k, out var v) && decimal.TryParse(v, System.Globalization.NumberStyles.Number, System.Globalization.CultureInfo.InvariantCulture, out var x) ? x : d;
        var cfg = new MatchSettings(Dec("match.min_coverage", 0.6m), (int)Dec("match.min_evidence", 2), (int)Dec("match.top_k", 6));
        var minScore = (double)Dec("match.min_score", (decimal)CandidateRetriever.MinScore);
        var marker = settings.GetValueOrDefault("program.group_c.marker") ?? "";

        var corpus = await bu.GetCorpusAsync(marker, ct);
        var catalogVersion = await bu.GetCatalogVersionAsync(ct);
        var received = (await requests.GetReceivedAsync(caseId, ct)).ToDictionary(r => r.CourseId);
        var stored = (await documents.GetStoredAsync(caseId, ct)).ToDictionary(d => d.DocId);
        var suggestedCache = new Dictionary<string, IReadOnlyList<SuggestedEquivalency>>();

        int matched = 0, fromCache = 0, calls = 0, unreadable = 0;
        foreach (var row in rows)
        {
            try
            {
                var (text, sha, problem, source) = await ReadSyllabusAsync(received.GetValueOrDefault(row.CourseId), stored, ct);
                if (problem is not null)
                {
                    await SaveUnreadableAsync(row, problem, source, sha, catalogVersion, ct);
                    unreadable++; continue;
                }

                if (!suggestedCache.TryGetValue(row.InstitutionId ?? "", out var suggested))
                    suggestedCache[row.InstitutionId ?? ""] = suggested = row.InstitutionId is null ? [] : await equivalencies.GetSuggestedAsync(row.InstitutionId, ct);
                var normCode = CourseCode.Normalise(row.Code);
                var hints = suggested.Where(s => CourseCode.Normalise(s.Code) == normCode).Select(s => s.BuCourse).ToList();

                var candidates = CandidateRetriever.Retrieve(corpus, text!, row.Title, hints, cfg.TopK, minScore);
                var input = new MatchInput(text!, row.Code, row.Title, row.CreditsBu, candidates, InjectionScan.Suspicious(text));

                if (candidates.Count == 0)
                {
                    var none = new MatchDecision(MatchKind.Elective, null, null, [], Band.Medium,
                        "Nothing in the BU catalogue resembles this course closely enough to compare, so it is proposed as an elective.", [],
                        ["No BU syllabus shares enough subject matter with this course (search score below the threshold)."], [], input.InjectionSuspected);
                    await SaveAsync(row, none, candidates, "none", sha, catalogVersion, null, ct);
                    matched++; continue;
                }

                var key = FileHash.Sha256Hex(Encoding.UTF8.GetBytes($"{AzureCourseMatcher.PromptVersion}|{catalogVersion}|{MatchValidator.Norm(text)}|{string.Join(',', candidates.Select(c => c.Code))}"));
                ModelMatch model; MatchModelUsage? usage = null; var src = "ai";
                if (await matches.GetCachedAsync(key, ct) is { } cached) { model = JsonSerializer.Deserialize<ModelMatch>(cached, Json)!; src = "cache"; fromCache++; }
                else
                {
                    var result = await matcher.CompareAsync(input, ct);
                    model = result.Match; usage = result.Usage; calls++;
                    if (usageLog is not null) await usageLog.RecordAsync(new(caseId, "match", usage.Model, usage.InputTokens, usage.OutputTokens, usage.CachedTokens, (int)usage.Elapsed.TotalMilliseconds, row.Code), ct);
                    await matches.SaveCacheAsync(key, result.Raw, usage.Model, ct);
                }

                var decision = MatchValidator.Validate(model, input, cfg);
                await SaveAsync(row, decision, candidates, src, sha, catalogVersion, usage, ct);
                matched++;
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                // A fault of ours (model or network): the course stays SYLLABUS_RECEIVED and the sweep tries again.
                log.LogWarning(ex, "Matching {Code} in {Case} failed; it will be retried.", row.Code, caseId);
            }
        }

        // Every course either decided, proposed, or not eligible: the case is ready for an evaluator.
        var all = await courses.GetForMatchingAsync(caseId, ct);
        var waiting = all.Count(r => r.Status is "AWAITING_SYLLABUS" or "SYLLABUS_RECEIVED" or "MAYBE");
        var theCase = await cases.FindAsync(caseId, ct);
        if (waiting == 0 && matched + unreadable > 0 && theCase is { Status: "MATCHING" or "AWAITING_SYLLABUS" }) await cases.SetStatusAsync(caseId, "READY_FOR_EVALUATOR", ct);

        return new(matched, fromCache, calls, unreadable, $"{matched} recommendation(s) made ({calls} model call(s), {fromCache} reused), {unreadable} need a person to read the syllabus");
    }

    private async Task<(string? Text, string? Sha, string? Problem, string Source)> ReadSyllabusAsync(
        SyllabusRequestRepository.ReceivedSyllabus? received, IReadOnlyDictionary<long, DocumentRepository.StoredDocument> stored, CancellationToken ct)
    {
        if (received is null) return (null, null, "no syllabus is recorded for this course", "unreadable");
        if (received.DocId is null) return (null, null, $"the student sent a link ({received.SourceUrl}); a person needs to read the page", "link");
        if (!stored.TryGetValue(received.DocId.Value, out var doc)) return (null, null, "the stored file is missing", "unreadable");
        if (!doc.FileName.TrimEnd('.', ' ').EndsWith(".pdf", StringComparison.OrdinalIgnoreCase)) return (null, doc.Sha256, $"{doc.FileName} is a Word file, which cannot be read automatically yet", "unreadable");
        var bytes = await files.ReadAsync(doc.Path, ct);
        var extract = await PdfTextExtractor.ExtractAsync(bytes, ct);
        if (!extract.Success || extract.LooksScanned || extract.CharCount < 300)
            return (null, doc.Sha256, $"{doc.FileName} has no readable text (a scan or an empty file)", "unreadable");
        return (extract.Text, doc.Sha256, null, "ai");
    }

    private async Task SaveUnreadableAsync(CourseRepository.CourseMatchRow row, string problem, string source, string? sha, string catalogVersion, CancellationToken ct)
    {
        var d = new MatchDecision(MatchKind.NeedsReview, null, null, [], Band.Low, $"A person needs to read this course's syllabus: {problem}.", [], [problem], [], false);
        await SaveAsync(row, d, [], source == "link" ? "link" : "unreadable", sha, catalogVersion, null, ct);
    }

    private async Task SaveAsync(CourseRepository.CourseMatchRow row, MatchDecision d, IReadOnlyList<BuCandidate> offered, string source, string? sha, string catalogVersion, MatchModelUsage? usage, CancellationToken ct)
    {
        await matches.SaveAsync(new CourseMatchRecord(
            row.CaseId, row.CourseId, d.Kind.ToString(), d.BuCourse, d.ClosestBuCourse, d.CombinedWith.Count == 0 ? null : JsonSerializer.Serialize(d.CombinedWith), d.Confidence.ToString(), d.Summary,
            JsonSerializer.Serialize(d, Json), JsonSerializer.Serialize(offered.Select(c => new { c.Code, c.Title, c.Score, c.MatchedTerms, c.FromHint }), Json),
            source, sha, catalogVersion, usage?.Model, usage?.InputTokens, usage?.OutputTokens, usage?.CachedTokens), ct);
        await courses.SetStatusAsync(row.CourseId, "MATCH_PROPOSED", ct);
    }
}

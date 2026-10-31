using System.Globalization;
using TransferAgent.Core.Rules;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public sealed record DashboardBucket(string Key, string Label, int Count);
public sealed record DashboardList(string Title, string[] Columns, List<string[]> Rows);

// The dashboard and the AI metrics page: where every case and course stands, and what the AI work behind them used and cost. Everything is read from the
// database on every refresh; nothing is stored. It shows case ids, course codes, statuses and token counts only, never a student's name, id or email.
public sealed class DashboardService(DashboardRepository repo, RulesConfigRepository rules, MetricsReport metricsReport, MetricsRepository metricsRepo, TimeProvider clock)
{
    private sealed record CaseBucket(string Key, string Label, string[] Statuses);

    // case status -> the five groups of the dashboard
    private static readonly CaseBucket[] CaseBuckets =
    [
        new("open", "Open", ["INTAKE", "NEEDS_INFO"]),
        new("awaiting", "Awaiting documents", ["AWAITING_SYLLABUS"]),
        new("review", "In review", ["MATCHING", "READY_FOR_EVALUATOR", "WITH_EVALUATOR", "HUMAN_REVIEW"]),
        new("decided", "Decided", ["DECISION_RECEIVED", "READY_TO_POST"]),
        new("posted", "Posted", ["POSTING_SENT", "CLOSED"]),
    ];

    private static readonly (string Key, string Label)[] CourseBuckets =
    [
        ("notmatched", "Not matched yet"), ("matching", "Matching..."), ("syllabus", "Syllabus needed"), ("suggested", "Suggested · needs review"),
        ("mapping", "Approved mapping found"), ("blocked", "Blocked by program rule"), ("final", "Final decision"),
    ];

    private static readonly (string Key, string Label)[] DeadlineBuckets =
    [
        ("overdue", "Overdue"), ("d30", "Due in 30 days or less"), ("d90", "31 to 90 days"), ("d180", "91 to 180 days"), ("dmore", "More than 180 days"),
    ];

    private static string CaseBucketOf(string status) => CaseBuckets.FirstOrDefault(b => b.Statuses.Contains(status, StringComparer.OrdinalIgnoreCase))?.Key ?? "review";

    private static string CourseBucketOf(string status, bool blocked) => status.ToUpperInvariant() switch
    {
        "MAYBE" when blocked => "blocked",
        "SYLLABUS_RECEIVED" => "matching",
        "AWAITING_SYLLABUS" => "syllabus",
        "MATCH_PROPOSED" or "WITH_EVALUATOR" or "INFO_REQUESTED" => "suggested",
        "MATCHED" => "mapping",
        "APPROVED" or "ELECTIVE" or "DENIED" => "final",
        _ => "notmatched",
    };

    // a course is decided once a standing decision was applied or an evaluator decided it
    private static bool Decided(string bucket) => bucket is "mapping" or "final";

    private static string DeadlineBucketOf(DeadlineStatus s) => s.Passed ? "overdue" : s.DaysRemaining <= 30 ? "d30" : s.DaysRemaining <= 90 ? "d90" : s.DaysRemaining <= 180 ? "d180" : "dmore";

    // The deadline group of every case that is still open (decided and posted cases no longer count). A case whose start term has no known date has no deadline.
    private async Task<List<(string CaseId, string Bucket)>> OpenDeadlinesAsync(CancellationToken ct)
    {
        var config = await rules.LoadAsync(ct);
        var today = DateOnly.FromDateTime(clock.GetUtcNow().UtcDateTime);
        var result = new List<(string, string)>();
        foreach (var c in await repo.GetOpenCaseTermsAsync(ct))
        {
            if (CaseBucketOf(c.Status) is "decided" or "posted") continue;
            if (DeadlinePolicy.Status(c.StartTerm, today, config) is { } s) result.Add((c.CaseId, DeadlineBucketOf(s)));
        }
        return result;
    }

    public async Task<object> DataAsync(CancellationToken ct = default)
    {
        var cases = await repo.GetCasesAsync(ct);
        var courses = await repo.GetCoursesAsync(ct);
        var deadlines = await OpenDeadlinesAsync(ct);
        var m = await repo.GetMatchResolutionAsync(ct);

        var caseBuckets = CaseBuckets.Select(b => new DashboardBucket(b.Key, b.Label, cases.Count(c => CaseBucketOf(c.Status) == b.Key))).ToList();
        var courseBuckets = CourseBuckets.Select(b => new DashboardBucket(b.Key, b.Label, courses.Count(c => CourseBucketOf(c.Status, c.Blocked) == b.Key))).ToList();
        var deadlineBuckets = DeadlineBuckets.Select(b => new DashboardBucket("dl_" + b.Key, b.Label, deadlines.Count(d => d.Bucket == b.Key))).ToList();
        var decided = courses.Count(c => Decided(CourseBucketOf(c.Status, c.Blocked)));
        var open = cases.Count(c => !c.Status.Equals("CLOSED", StringComparison.OrdinalIgnoreCase));
        var resolved = m.Equivalency + m.Reused + m.NewRun;
        return new
        {
            generatedUtc = clock.GetUtcNow().UtcDateTime,
            cases = new { total = cases.Count, open, pastDeadline = deadlines.Count(d => d.Bucket == "overdue"), buckets = caseBuckets },
            courses = new { total = courses.Count, decided, waiting = courses.Count - decided, percentDecided = courses.Count == 0 ? 0 : (int)Math.Round(100.0 * decided / courses.Count), buckets = courseBuckets },
            matches = new { equivalency = m.Equivalency, reused = m.Reused, newRun = m.NewRun, total = resolved, percentWithoutAgent = resolved == 0 ? 0 : (int)Math.Round(100.0 * (m.Equivalency + m.Reused) / resolved) },
            deadlines = deadlineBuckets,
        };
    }

    // kind "cases": a case group key, open, all, or a deadline group (dl_...).  kind "courses": a course group key, or waiting, decided, all.
    public async Task<DashboardList?> ListAsync(string kind, string bucket, CancellationToken ct = default)
    {
        if (kind == "cases")
        {
            var cases = (await repo.GetCasesAsync(ct)).ToList();
            IEnumerable<CaseListRow> pick;
            string title;
            if (bucket == "all") { pick = cases; title = "All cases"; }
            else if (bucket == "open") { pick = cases.Where(c => !c.Status.Equals("CLOSED", StringComparison.OrdinalIgnoreCase)); title = "Open cases"; }
            else if (bucket == "pastdeadline" || bucket.StartsWith("dl_", StringComparison.Ordinal))
            {
                var key = bucket == "pastdeadline" ? "overdue" : bucket[3..];
                var label = DeadlineBuckets.FirstOrDefault(b => b.Key == key).Label;
                if (label is null) return null;
                var ids = (await OpenDeadlinesAsync(ct)).Where(d => d.Bucket == key).Select(d => d.CaseId).ToHashSet();
                pick = cases.Where(c => ids.Contains(c.CaseId));
                title = key == "overdue" ? "Open cases past their deadline" : $"Open cases: {label}";
            }
            else if (CaseBuckets.FirstOrDefault(b => b.Key == bucket) is { } b) { pick = cases.Where(c => CaseBucketOf(c.Status) == b.Key); title = $"Cases: {b.Label}"; }
            else return null;
            return new(title, ["Case", "Status", "Courses", "Opened", "Last change"],
                pick.Select(c => new[] { c.CaseId, Pretty(c.Status), c.Courses.ToString(), c.Created.ToString("yyyy-MM-dd"), c.Updated.ToString("yyyy-MM-dd HH:mm") + " UTC" }).ToList());
        }
        if (kind == "courses")
        {
            var courses = (await repo.GetCoursesAsync(ct)).Select(c => (Row: c, Bucket: CourseBucketOf(c.Status, c.Blocked))).ToList();
            IEnumerable<(CourseListRow Row, string Bucket)> pick;
            string title;
            if (bucket == "all") { pick = courses; title = "All courses"; }
            else if (bucket == "waiting") { pick = courses.Where(c => !Decided(c.Bucket)); title = "Courses waiting for a decision"; }
            else if (bucket == "decided") { pick = courses.Where(c => Decided(c.Bucket)); title = "Courses decided"; }
            else if (CourseBuckets.FirstOrDefault(b => b.Key == bucket) is { Key: not null } b) { pick = courses.Where(c => c.Bucket == b.Key); title = $"Courses: {b.Label}"; }
            else return null;
            return new(title, ["Case", "Course", "Title", "Status"],
                pick.Select(c => new[] { c.Row.CaseId, c.Row.Code ?? "", c.Row.Title ?? "", Pretty(c.Row.Status) + (c.Row.Blocked ? " (blocked by a program rule)" : "") }).ToList());
        }
        return null;
    }

    private static string Pretty(string status) => CultureInfo.InvariantCulture.TextInfo.ToTitleCase(status.Replace('_', ' ').ToLowerInvariant());

    private static readonly Dictionary<string, (string Label, string What)> Agents = new()
    {
        ["parse"] = ("Reading transcripts", "extracts every course, credit and grade from an uploaded transcript"),
        ["match"] = ("Matching to BU courses", "compares a student's syllabus with the official BU syllabi and recommends a decision, quoting evidence"),
        ["interpret"] = ("Reading evaluator replies", "turns a free-text evaluator reply into decisions when the standard format is not used"),
    };

    // What the AI work used and cost. Tokens and times are exactly what the model service reported for each call; the cost is an ESTIMATE from the prices in rule_settings.
    public async Task<object> MetricsAsync(CancellationToken ct = default)
    {
        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r);
        decimal Price(string key, decimal fallback) => settings.TryGetValue(key, out var r) && decimal.TryParse(r.Value, NumberStyles.Number, CultureInfo.InvariantCulture, out var v) ? v : fallback;
        var pIn = Price("llm.price_input_per_1m", 2.5m); var pCached = Price("llm.price_cached_per_1m", 1.25m); var pOut = Price("llm.price_output_per_1m", 10m);
        var confirmed = new[] { "llm.price_input_per_1m", "llm.price_cached_per_1m", "llm.price_output_per_1m" }.All(k => settings.TryGetValue(k, out var r) && r.Confirmed);
        decimal Usd(long input, long cached, long output) => ((input - cached) * pIn + cached * pCached + output * pOut) / 1_000_000m;

        var usage = await repo.GetUsageByModelAsync(ct);
        var perCase = (await metricsRepo.GetUsageByCaseAsync(null, ct)).GroupBy(u => u.CaseId)
            .Select(g => new { caseId = g.Key, calls = g.Sum(x => x.Calls), tokens = g.Sum(x => x.InputTokens + x.OutputTokens), costUsd = Usd(g.Sum(x => x.InputTokens), g.Sum(x => x.CachedTokens), g.Sum(x => x.OutputTokens)) })
            .OrderByDescending(x => x.caseId).ToList();
        var recent = await repo.GetRecentCallsAsync(15, ct);
        var snap = await metricsReport.BuildAsync(null, ct);

        var calls = usage.Sum(u => u.Calls); var input = usage.Sum(u => u.InputTokens); var cached = usage.Sum(u => u.CachedTokens); var output = usage.Sum(u => u.OutputTokens);
        var cost = Usd(input, cached, output);
        var avgSeconds = calls == 0 ? 0 : usage.Sum(u => u.AvgMs * u.Calls) / calls / 1000.0;
        var agents = usage.GroupBy(u => u.Agent).Select(g =>
        {
            var def = Agents.GetValueOrDefault(g.Key, (g.Key, ""));
            var n = g.Sum(x => x.Calls);
            return new
            {
                key = g.Key, label = def.Item1, what = def.Item2, calls = n, inputTokens = g.Sum(x => x.InputTokens), cachedTokens = g.Sum(x => x.CachedTokens), outputTokens = g.Sum(x => x.OutputTokens),
                costUsd = Usd(g.Sum(x => x.InputTokens), g.Sum(x => x.CachedTokens), g.Sum(x => x.OutputTokens)), avgSeconds = n == 0 ? 0 : g.Sum(x => x.AvgMs * x.Calls) / n / 1000.0,
                slowestSeconds = g.Max(x => x.MaxMs) / 1000.0,
            };
        }).OrderByDescending(a => a.costUsd).ToList();

        var lookups = snap.MatchAi + snap.MatchCache;
        return new
        {
            generatedUtc = clock.GetUtcNow().UtcDateTime,
            totals = new
            {
                calls, inputTokens = input, cachedTokens = cached, outputTokens = output, totalTokens = input + output, costUsd = cost, costUsdWithoutCache = Usd(input, 0, output),
                casesUsingAi = perCase.Count, costPerCaseUsd = perCase.Count == 0 ? 0 : cost / perCase.Count, tokensPerCase = perCase.Count == 0 ? 0 : (input + output) / perCase.Count, avgSeconds,
            },
            prices = new { model = usage.Select(u => u.Model).FirstOrDefault(m => m is not null) ?? "", inputPer1m = pIn, cachedPer1m = pCached, outputPer1m = pOut, confirmed },
            agents,
            cases = perCase,
            savings = new
            {
                courses = snap.Courses, byEarlierDecision = snap.ReuseExact, matcherFromModel = snap.MatchAi, matcherFromCache = snap.MatchCache, matcherNoCall = snap.MatchNone,
                cacheHitPercent = lookups == 0 ? 0 : (int)Math.Round(100.0 * snap.MatchCache / lookups), callsAvoided = snap.ReuseSavedCalls + snap.MatchCache,
            },
            speed = new
            {
                flaggedToTold = snap.Total.Text, firstResponse = snap.Receipt.Text, waitingOnStudent = snap.StudentWait.Text, waitingOnEvaluator = snap.EvaluatorWait.Text,
                systemToPacket = snap.SystemToPacket.Text, systemToTell = snap.SystemToTell.Text,
            },
            recent = recent.Select(r => new
            {
                atUtc = r.At, caseId = r.CaseId, agent = Agents.GetValueOrDefault(r.Agent, (r.Agent, "")).Item1, model = r.Model, inputTokens = r.InputTokens, cachedTokens = r.CachedTokens,
                outputTokens = r.OutputTokens, seconds = (r.ElapsedMs ?? 0) / 1000.0, costUsd = Usd(r.InputTokens, r.CachedTokens, r.OutputTokens),
            }).ToList(),
        };
    }
}

using System.Globalization;
using System.Text;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public sealed record Median(int N, double? Minutes)
{
    public string Text => Minutes is null ? "n/a (no data)" : Minutes < 1 ? $"{Minutes * 60:0} seconds (n={N})" : Minutes < 120 ? $"{Minutes:0.#} minutes (n={N})" : $"{Minutes / 60:0.#} hours (n={N})";
}

public sealed record AgentCost(string Agent, int Calls, long InputTokens, long OutputTokens, long CachedTokens, decimal Usd);

public sealed record MetricsSnapshot(
    int Cases, IReadOnlyList<(string Status, int Count)> ByStatus, int Courses, int Flagged,
    int ReuseExact, int ReuseSavedCalls, int MatchAi, int MatchCache, int MatchNone, int MatchUnreadable,
    IReadOnlyList<AgentCost> Agents, decimal TotalUsd, decimal TotalUsdUncached, decimal UsdPerCase, long TokensPerCase, decimal UsdPerCaseWithModel,
    Median Total, Median SystemToAsk, Median StudentWait, Median SystemToPacket, Median EvaluatorWait, Median SystemToTell, Median Receipt, bool PricesConfirmed);

// Task 8.1: the supporting numbers for the Team Response. The one committed outcome is the median time from a course being flagged "maybe" to the student
// being told the decision, split into who is waiting (student, evaluator) and what the system itself adds.
public sealed class MetricsReport(MetricsRepository metrics, RulesConfigRepository rules)
{
    public async Task<MetricsSnapshot> BuildAsync(IReadOnlyCollection<string>? caseIds = null, CancellationToken ct = default)
    {
        var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r);
        decimal Price(string key, decimal d) => settings.TryGetValue(key, out var r) && decimal.TryParse(r.Value, NumberStyles.Number, CultureInfo.InvariantCulture, out var v) ? v : d;
        var pIn = Price("llm.price_input_per_1m", 2.5m); var pCached = Price("llm.price_cached_per_1m", 1.25m); var pOut = Price("llm.price_output_per_1m", 10m);
        var confirmed = new[] { "llm.price_input_per_1m", "llm.price_cached_per_1m", "llm.price_output_per_1m" }.All(k => settings.TryGetValue(k, out var r) && r.Confirmed);

        var byCase = await metrics.GetUsageByCaseAsync(caseIds, ct);
        decimal Usd(long input, long cached, long output) => ((input - cached) * pIn + cached * pCached + output * pOut) / 1_000_000m;
        var agents = byCase.GroupBy(u => u.Agent).Select(g => new AgentCost(g.Key, g.Sum(x => x.Calls), g.Sum(x => x.InputTokens), g.Sum(x => x.OutputTokens), g.Sum(x => x.CachedTokens),
            Usd(g.Sum(x => x.InputTokens), g.Sum(x => x.CachedTokens), g.Sum(x => x.OutputTokens)))).OrderBy(a => a.Agent).ToList();
        var total = agents.Sum(a => a.Usd);

        var statuses = await metrics.GetCaseCountsAsync(caseIds, ct);
        var cases = statuses.Sum(s => s.Count);
        var casesWithModel = byCase.Select(u => u.CaseId).Distinct().Count();
        var steps = (await metrics.GetReuseStepsAsync(caseIds, ct)).ToDictionary(s => s.Step);
        var sources = (await metrics.GetMatchSourcesAsync(caseIds, ct)).ToDictionary(s => s.Source, s => s.Count);
        var timelines = await metrics.GetTimelinesAsync(caseIds, ct);

        Median M(IEnumerable<double> minutes) { var l = minutes.OrderBy(x => x).ToList(); return new(l.Count, l.Count == 0 ? null : l.Count % 2 == 1 ? l[l.Count / 2] : (l[l.Count / 2 - 1] + l[l.Count / 2]) / 2); }
        static double Min(DateTime? from, DateTime? to) => (to!.Value - from!.Value).TotalMinutes;
        var told = timelines.Where(t => t.ToldAt is not null && t.DecidedAt is not null).ToList();
        var receipts = await metrics.GetReceiptLatenciesAsync(caseIds, ct);

        return new(cases, statuses, await metrics.CountCoursesAsync(caseIds, ct), timelines.Count,
            steps.TryGetValue("exact", out var ex) ? ex.Count : 0, steps.TryGetValue("exact", out var ex2) ? ex2.SavedLlmCalls : 0,
            sources.GetValueOrDefault("ai"), sources.GetValueOrDefault("cache"), sources.GetValueOrDefault("none"), sources.GetValueOrDefault("unreadable") + sources.GetValueOrDefault("link"),
            agents, total, agents.Sum(a => Usd(a.InputTokens, 0, a.OutputTokens)), cases == 0 ? 0 : total / cases, cases == 0 ? 0 : agents.Sum(a => a.InputTokens + a.OutputTokens) / cases, casesWithModel == 0 ? 0 : total / casesWithModel,
            M(told.Select(t => Min(t.FlaggedAt, t.ToldAt))),
            M(told.Where(t => t.RequestedAt is not null).Select(t => Min(t.FlaggedAt, t.RequestedAt))),
            M(told.Where(t => t.RequestedAt is not null && t.ReceivedAt is not null).Select(t => Min(t.RequestedAt, t.ReceivedAt))),
            M(told.Where(t => t.ReceivedAt is not null && t.PacketSentAt is not null).Select(t => Min(t.ReceivedAt, t.PacketSentAt))),
            M(told.Where(t => t.PacketSentAt is not null).Select(t => Min(t.PacketSentAt, t.DecidedAt))),
            M(told.Select(t => Min(t.DecidedAt, t.ToldAt))),
            M(receipts.Select(r => (r.ReceiptSentAt - r.PickedUpAt).TotalMinutes)), confirmed);
    }

    public static string Render(MetricsSnapshot m, string title = "Measured metrics")
    {
        var sb = new StringBuilder();
        string Pct(int a, int b) => b == 0 ? "n/a" : $"{100.0 * a / b:0}%";
        sb.AppendLine($"# {title}").AppendLine();
        sb.AppendLine($"Cases measured: {m.Cases} ({string.Join(", ", m.ByStatus.Select(s => $"{s.Count} {s.Status}"))}); courses: {m.Courses}; courses that needed a syllabus (\"maybe\"): {m.Flagged}.").AppendLine();

        sb.AppendLine("## The one outcome: a course flagged \"maybe\" -> the student is told the decision").AppendLine();
        sb.AppendLine($"- Median, flagged -> student told: **{m.Total.Text}**");
        sb.AppendLine("- Where the time goes (median per course):");
        sb.AppendLine($"  - system, flagged -> syllabus asked: {m.SystemToAsk.Text}");
        sb.AppendLine($"  - **waiting on the student** (asked -> syllabus received): {m.StudentWait.Text}");
        sb.AppendLine($"  - system, syllabus received -> packet at the evaluator (matching included): {m.SystemToPacket.Text}");
        sb.AppendLine($"  - **waiting on the evaluator** (packet sent -> decision confirmed): {m.EvaluatorWait.Text}");
        sb.AppendLine($"  - system, decision confirmed -> student told: {m.SystemToTell.Text}");
        sb.AppendLine($"- Time to first response (message picked up -> receipt sent): {m.Receipt.Text}").AppendLine();

        sb.AppendLine("## Reuse and cost").AppendLine();
        var lookups = m.ReuseExact + m.Flagged;
        sb.AppendLine($"- Courses resolved by an earlier BU decision (no matcher call, no evaluator): {m.ReuseExact} of {m.Courses} ({Pct(m.ReuseExact, m.Courses)}); model calls saved: {m.ReuseSavedCalls}");
        sb.AppendLine($"- Matcher answers: {m.MatchAi} from the model, {m.MatchCache} from the cache (cache-hit rate {Pct(m.MatchCache, m.MatchAi + m.MatchCache)}), {m.MatchNone} without a call (nothing resembled the course), {m.MatchUnreadable} needing a person to read the syllabus");
        sb.AppendLine("- Model usage and cost" + (m.PricesConfirmed ? "" : " (prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices)") + ":");
        sb.AppendLine("  | Agent | Calls | Input tokens | of which cached | Output tokens | Cost (USD) |").AppendLine("  |---|---|---|---|---|---|");
        foreach (var a in m.Agents) sb.AppendLine($"  | {a.Agent} | {a.Calls} | {a.InputTokens} | {a.CachedTokens} | {a.OutputTokens} | {a.Usd:0.0000} |");
        sb.AppendLine($"  | **total** | {m.Agents.Sum(a => a.Calls)} | {m.Agents.Sum(a => a.InputTokens)} | {m.Agents.Sum(a => a.CachedTokens)} | {m.Agents.Sum(a => a.OutputTokens)} | **{m.TotalUsd:0.0000}** |");
        sb.AppendLine($"- The same calls with NO prompt-cache discount (worst case, e.g. the first run of the day): {m.TotalUsdUncached:0.0000} USD. Cached tokens are input the model service had already seen in a recent call; they are billed at the cached price.");
        sb.AppendLine($"- Per case: {m.UsdPerCase:0.0000} USD and {m.TokensPerCase} tokens on average over all cases; {m.UsdPerCaseWithModel:0.0000} USD over the cases that used the model at all.");
        return sb.ToString();
    }
}

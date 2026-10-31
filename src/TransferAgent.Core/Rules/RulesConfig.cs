using System.Globalization;

namespace TransferAgent.Core.Rules;

public enum CreditRounding { Truncate, Round }

// credits x Numerator / Denominator. Confirmed = stated in the brief or confirmed by BU; otherwise it is an assumption and the engine
// sends anything that depends on it to a person.
public sealed record CreditRatio(decimal Numerator, decimal Denominator, bool Confirmed);

public sealed record TermStart(int Month, int Day, bool Confirmed);

// Every number a rule uses, in one place. Defaults match the seed rows of the Azure SQL table rule_settings, which is where they are
// edited (a test checks that the two agree).
public sealed record RulesConfig(
    CreditRounding Rounding,
    IReadOnlyDictionary<string, CreditRatio> Ratios,      // keyed by academic calendar: semester, quarter, trimester
    string MinimumGrade,                                  // the lowest letter that counts: "C"
    int DeadlineMonths,
    IReadOnlyList<int> ReminderDays,
    IReadOnlyDictionary<string, TermStart> TermStarts,    // fall, spring, summer, winter
    string HubNote,
    ProgramRulesConfig Programs)
{
    public static readonly RulesConfig Default = new(
        CreditRounding.Truncate,
        new Dictionary<string, CreditRatio>
        {
            ["semester"] = new(1m, 1m, true),
            ["quarter"] = new(2m, 3m, true),          // the brief: a quarter credit is two-thirds of a semester credit
            ["trimester"] = new(2m, 3m, false),       // assumption: confirm with BU
        },
        "C",
        12,
        [60, 30, 7],
        new Dictionary<string, TermStart>
        {
            ["fall"] = new(9, 1, false),               // assumptions: confirm the exact start dates with BU
            ["spring"] = new(1, 15, false),
            ["summer"] = new(5, 15, false),
            ["winter"] = new(1, 1, false),
        },
        "Note: transfer courses do not earn BU Hub units or count toward your BU GPA.",
        ProgramRulesConfig.Default);

    // Builds a config from rule_settings rows; any key that is missing or unreadable keeps its default.
    public static RulesConfig FromSettings(IEnumerable<(string Key, string Value, bool Confirmed)> rows)
    {
        var map = rows.ToDictionary(r => r.Key.Trim().ToLowerInvariant(), r => r);
        var d = Default;

        var ratios = d.Ratios.ToDictionary(kv => kv.Key, kv => kv.Value);
        foreach (var calendar in d.Ratios.Keys)
            if (map.TryGetValue($"credits.ratio.{calendar}", out var r) && ParseFraction(r.Value) is { } f)
                ratios[calendar] = new CreditRatio(f.Num, f.Den, r.Confirmed);

        var starts = d.TermStarts.ToDictionary(kv => kv.Key, kv => kv.Value);
        foreach (var term in d.TermStarts.Keys)
            if (map.TryGetValue($"term.start.{term}", out var r) && ParseMonthDay(r.Value) is { } md)
                starts[term] = new TermStart(md.Month, md.Day, r.Confirmed);

        return new RulesConfig(
            map.TryGetValue("credits.rounding", out var rounding) && rounding.Value.Trim().Equals("round", StringComparison.OrdinalIgnoreCase) ? CreditRounding.Round : CreditRounding.Truncate,
            ratios,
            map.TryGetValue("grade.minimum", out var min) && !string.IsNullOrWhiteSpace(min.Value) ? min.Value.Trim().ToUpperInvariant() : d.MinimumGrade,
            map.TryGetValue("deadline.months", out var months) && int.TryParse(months.Value, out var m) && m > 0 ? m : d.DeadlineMonths,
            map.TryGetValue("deadline.reminder_days", out var days) ? ParseDays(days.Value) ?? d.ReminderDays : d.ReminderDays,
            starts,
            map.TryGetValue("hub.note", out var hub) && !string.IsNullOrWhiteSpace(hub.Value) ? hub.Value.Trim() : d.HubNote,
            ProgramsFrom(map, d.Programs));
    }

    private static ProgramRulesConfig ProgramsFrom(Dictionary<string, (string Key, string Value, bool Confirmed)> map, ProgramRulesConfig d)
    {
        string Text(string key, string fallback) => map.TryGetValue(key, out var r) && !string.IsNullOrWhiteSpace(r.Value) ? r.Value.Trim() : fallback;
        int Whole(string key, int fallback) => map.TryGetValue(key, out var r) && int.TryParse(r.Value, out var n) && n > 0 ? n : fallback;
        int? OptionalWhole(string key, int? fallback) => map.TryGetValue(key, out var r) && int.TryParse(r.Value, out var n) && n > 0 ? n : fallback;

        var intro = map.TryGetValue("program.biology.intro_courses", out var ic)
            ? ic.Value.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).ToList() : [];
        return new ProgramRulesConfig(
            Text("program.group_c.marker", d.BuOnlyMarker),
            Text("program.economics.name", d.EconomicsProgram),
            Whole("program.economics.upper_level_from", d.EconomicsUpperLevelFrom),
            Whole("program.economics.upper_transfer_max", d.EconomicsUpperTransferMax),
            Text("program.biology.name", d.BiologyProgram),
            intro.Count > 0 ? intro : d.BiologyIntroCourses,
            Whole("program.biology.beyond_intro_min_at_bu", d.BiologyBeyondIntroMinAtBu),
            OptionalWhole("program.biology.beyond_intro_total", d.BiologyBeyondIntroTotal));
    }

    private static (decimal Num, decimal Den)? ParseFraction(string v)
    {
        var parts = v.Split('/');
        if (parts.Length == 2 && decimal.TryParse(parts[0], NumberStyles.Number, CultureInfo.InvariantCulture, out var n)
            && decimal.TryParse(parts[1], NumberStyles.Number, CultureInfo.InvariantCulture, out var den) && n > 0 && den > 0) return (n, den);
        return decimal.TryParse(v, NumberStyles.Number, CultureInfo.InvariantCulture, out var whole) && whole > 0 ? (whole, 1m) : null;
    }

    private static (int Month, int Day)? ParseMonthDay(string v)
    {
        var parts = v.Split('-');
        return parts.Length == 2 && int.TryParse(parts[0], out var month) && int.TryParse(parts[1], out var day)
               && month is >= 1 and <= 12 && day is >= 1 and <= 28 ? (month, day) : null;
    }

    private static IReadOnlyList<int>? ParseDays(string v)
    {
        var days = v.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(x => int.TryParse(x, out var n) && n > 0 ? n : -1).ToList();
        return days.Count > 0 && days.All(n => n > 0) ? days : null;
    }
}

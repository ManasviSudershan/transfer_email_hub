using System.Text.RegularExpressions;

namespace TransferAgent.Core.Rules;

// Approximate = the term start date is an assumption (not yet confirmed with BU), so the deadline can be a few weeks off.
public sealed record DeadlineStatus(DateOnly TermStart, DateOnly Deadline, int DaysRemaining, bool Passed, bool Approximate, IReadOnlyList<DateOnly> ReminderDates);

// The brief: transfer credit must be evaluated within one year of the start term (start_term + 1 year), with reminders at 60/30/7 days.
public static class DeadlinePolicy
{
    private static readonly Regex Term = new(@"\b(?<season>fall|spring|summer|winter)\b\D{0,12}(?<year>\d{4})|(?<year2>\d{4})\D{0,12}\b(?<season2>fall|spring|summer|winter)\b",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    // "Fall 2026" and "2026 Fall" are both understood. Anything else is null: no deadline is invented.
    public static DateOnly? TermStartDate(string? startTerm, RulesConfig config, out bool confirmed)
    {
        confirmed = false;
        if (string.IsNullOrWhiteSpace(startTerm)) return null;
        var m = Term.Match(startTerm);
        if (!m.Success) return null;

        var season = (m.Groups["season"].Success ? m.Groups["season"].Value : m.Groups["season2"].Value).ToLowerInvariant();
        var year = int.Parse(m.Groups["year"].Success ? m.Groups["year"].Value : m.Groups["year2"].Value);
        if (!config.TermStarts.TryGetValue(season, out var start) || year is < 1900 or > 2200) return null;

        confirmed = start.Confirmed;
        return new DateOnly(year, start.Month, start.Day);
    }

    public static DeadlineStatus? Status(string? startTerm, DateOnly today, RulesConfig config)
    {
        if (TermStartDate(startTerm, config, out var confirmed) is not { } start) return null;
        var deadline = start.AddMonths(config.DeadlineMonths);
        return new DeadlineStatus(
            start, deadline, deadline.DayNumber - today.DayNumber, today > deadline, !confirmed,
            config.ReminderDays.OrderByDescending(d => d).Select(d => deadline.AddDays(-d)).ToList());
    }
}

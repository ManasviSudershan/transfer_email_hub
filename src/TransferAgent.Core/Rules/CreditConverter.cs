namespace TransferAgent.Core.Rules;

// Reason is plain English and goes straight into the student and evaluator emails.
public sealed record CreditConversionResult(decimal? BuCredits, bool NeedsReview, string Reason);

public static class CreditConverter
{
    public static CreditConversionResult Convert(decimal? credits, string calendar, RulesConfig config)
    {
        if (credits is null or <= 0)
            return new(null, true, "The document shows no credit value for this course, so it cannot be converted.");

        var cal = (calendar ?? "").Trim().ToLowerInvariant();
        if (!config.Ratios.TryGetValue(cal, out var ratio))
            return new(null, true, "The document does not say whether the credits are semester or quarter credits, so they cannot be converted yet.");

        // Exact decimal arithmetic: 4 quarter credits are 2.666...; the brief says 2.66, so the default is to truncate, never round up.
        var exact = credits.Value * ratio.Numerator / ratio.Denominator;
        var bu = config.Rounding == CreditRounding.Truncate
            ? Math.Truncate(exact * 100m) / 100m
            : Math.Round(exact, 2, MidpointRounding.AwayFromZero);

        var reason = cal switch
        {
            "semester" => $"Your {credits:0.##}-credit semester course counts as {bu:0.##} BU credits (semester credits count one for one).",
            "quarter" => $"Your {credits:0.##}-credit quarter course converts to {bu:0.##} BU credits because BU counts a quarter credit as two-thirds of a semester credit.",
            _ => $"Your {credits:0.##}-credit {cal} course converts to {bu:0.##} BU credits ({ratio.Numerator:0.##}/{ratio.Denominator:0.##} of its credits).",
        };
        return ratio.Confirmed
            ? new(bu, false, reason)
            : new(bu, true, reason + $" This conversion ratio for {cal} credits has not been confirmed with BU, so a person will check it.");
    }
}

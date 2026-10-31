namespace TransferAgent.Core.Rules;

public static class CreditConversion
{
    // Quarter credits x 2/3, truncated (not rounded) to 2 decimals: 4 quarter credits -> 2.66.
    public static decimal QuarterToSemester(decimal quarterCredits) =>
        Math.Truncate(quarterCredits * 2m / 3m * 100m) / 100m;
}

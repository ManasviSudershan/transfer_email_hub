using TransferAgent.Core.Rules;

namespace TransferAgent.Core.Tests;

public class CreditConversionTests
{
    [Theory]
    [InlineData(4, 2.66)]
    [InlineData(3, 2.00)]
    [InlineData(5, 3.33)]
    [InlineData(0, 0)]
    public void Quarter_credits_convert_by_two_thirds_and_truncate(decimal quarter, decimal expected) =>
        Assert.Equal(expected, CreditConversion.QuarterToSemester(quarter));
}

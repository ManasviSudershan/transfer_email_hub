using TransferAgent.Core.Rules;

namespace TransferAgent.Core.Tests;

public class CalendarInferenceTests
{
    private static string? Infer(string[] terms, decimal[]? credits = null) =>
        CalendarInference.Infer(terms, (credits ?? [3m]).Select(c => (decimal?)c), out _);

    [Fact] public void Fall_and_spring_terms_over_several_terms_mean_semester() => Assert.Equal("semester", Infer(["2024 Fall", "2025 Spring", "2025 Fall", "2026 Spring"]));
    [Fact] public void Summer_alongside_does_not_change_that() => Assert.Equal("semester", Infer(["Fall 2024", "Spring 2025", "Summer 2025"]));
    [Fact] public void A_winter_term_means_it_might_be_quarters() => Assert.Null(Infer(["Fall 2024", "Winter 2025", "Spring 2025"]));
    [Fact] public void The_word_quarter_blocks_it() => Assert.Null(Infer(["Fall Quarter 2024", "Spring Quarter 2025", "Fall Quarter 2025"]));
    [Fact] public void Too_few_terms_is_not_enough() => Assert.Null(Infer(["Fall 2024", "Spring 2025"]));
    [Fact] public void Only_fall_terms_is_not_enough() => Assert.Null(Infer(["Fall 2023", "Fall 2024", "Fall 2025"]));
    [Fact] public void Unusual_credit_values_block_it() => Assert.Null(Infer(["Fall 2024", "Spring 2025", "Fall 2025"], [3m, 15m]));
    [Fact] public void No_terms_means_unknown() => Assert.Null(Infer([]));
}

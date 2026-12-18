from decimal import Decimal as D

from transfer_agent.domain.rules import calendar_inference


def infer(terms, credits=None):
    return calendar_inference.infer(terms, [D(c) for c in (credits or [3])])[0]


def test_fall_and_spring_terms_over_several_terms_mean_semester():
    assert infer(["2024 Fall", "2025 Spring", "2025 Fall", "2026 Spring"]) == "semester"


def test_summer_alongside_does_not_change_that():
    assert infer(["Fall 2024", "Spring 2025", "Summer 2025"]) == "semester"


def test_a_winter_term_means_it_might_be_quarters():
    assert infer(["Fall 2024", "Winter 2025", "Spring 2025"]) is None


def test_the_word_quarter_blocks_it():
    assert infer(["Fall Quarter 2024", "Spring Quarter 2025", "Fall Quarter 2025"]) is None


def test_too_few_terms_is_not_enough():
    assert infer(["Fall 2024", "Spring 2025"]) is None


def test_only_fall_terms_is_not_enough():
    assert infer(["Fall 2023", "Fall 2024", "Fall 2025"]) is None


def test_unusual_credit_values_block_it():
    assert infer(["Fall 2024", "Spring 2025", "Fall 2025"], [3, 15]) is None


def test_no_terms_means_unknown():
    assert infer([]) is None


def test_the_reason_is_disclosed():
    cal, reason = calendar_inference.infer(["Fall 2024", "Spring 2025", "Summer 2025"], [D(3)])
    assert cal == "semester"
    assert reason.endswith("with no Winter term or quarter numbering, so semester credits are assumed (staff can correct this).")
    assert "(with Summer)" in reason

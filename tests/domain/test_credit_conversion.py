from decimal import Decimal as D

import pytest

from transfer_agent.domain.rules import credit_conversion


@pytest.mark.parametrize("quarter,expected", [("4", "2.66"), ("3", "2.00"), ("5", "3.33"), ("0", "0")])
def test_quarter_credits_convert_by_two_thirds_and_truncate(quarter, expected):
    assert credit_conversion.quarter_to_semester(D(quarter)) == D(expected)


@pytest.mark.parametrize("value,expected", [("2.66", "2.66"), ("4", "4"), ("2.5", "2.5"), ("2.005", "2.01"), ("0", "0"), ("3.00", "3")])
def test_format_credits_matches_the_dotnet_0_hash_hash_format(value, expected):
    assert credit_conversion.format_credits(D(value)) == expected

"""The original quarter-to-semester helper, plus the decimal formatting/parsing helpers shared by the rules."""
from __future__ import annotations

import re
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal


def quarter_to_semester(quarter_credits: Decimal) -> Decimal:
    """Quarter credits x 2/3, truncated (not rounded) to 2 decimals: 4 quarter credits -> 2.66."""
    return (Decimal(quarter_credits) * Decimal(2) / Decimal(3) * Decimal(100)).to_integral_value(ROUND_DOWN) / Decimal(100)


def format_credits(value: Decimal | int) -> str:
    """The .NET custom format "0.##" (invariant): at most two decimals, rounded away from zero, no trailing zeros."""
    d = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text


def format_fixed2(value: Decimal | int) -> str:
    """The .NET format "0.00" (invariant)."""
    return format(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


_DECIMAL = re.compile(r"^\s*([+-])?([0-9][0-9,]*)?(?:\.([0-9]*))?([+-])?\s*$")


def try_parse_decimal(text: str) -> Decimal | None:
    """decimal.TryParse(text, NumberStyles.Number, InvariantCulture): white space, sign, thousands commas, decimal point."""
    m = _DECIMAL.match(text)
    if m is None:
        return None
    lead, whole, frac, trail = m.groups()
    if (whole is None and not frac) or (lead and trail):
        return None
    sign = lead or trail or "+"
    digits = (whole or "0").replace(",", "") + ("." + frac if frac else "")
    value = Decimal(digits)
    return -value if sign == "-" else value


_INT = re.compile(r"^\s*([+-]?[0-9]+)\s*$")


def try_parse_int(text: str) -> int | None:
    """int.TryParse(text): optional white space and sign; must fit in 32 bits."""
    m = _INT.match(text)
    if m is None:
        return None
    n = int(m.group(1))
    return n if -2147483648 <= n <= 2147483647 else None

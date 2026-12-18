"""Converts a course's credits to BU credits with exact decimal arithmetic."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from transfer_agent.domain.rules.credit_conversion import format_credits
from transfer_agent.domain.rules.rules_config import CreditRounding, RulesConfig


@dataclass(frozen=True, slots=True)
class CreditConversionResult:
    """Reason is plain English and goes straight into the student and evaluator emails."""

    bu_credits: Decimal | None
    needs_review: bool
    reason: str


def convert(credits: Decimal | None, calendar: str | None, config: RulesConfig) -> CreditConversionResult:
    if credits is None or credits <= 0:
        return CreditConversionResult(None, True, "The document shows no credit value for this course, so it cannot be converted.")

    cal = (calendar or "").strip().lower()
    ratio = config.ratios.get(cal)
    if ratio is None:
        return CreditConversionResult(None, True, "The document does not say whether the credits are semester or quarter credits, so they cannot be converted yet.")

    # Exact decimal arithmetic: 4 quarter credits are 2.666...; the brief says 2.66, so the default is to truncate, never round up.
    exact = Decimal(credits) * ratio.numerator / ratio.denominator
    if config.rounding == CreditRounding.Truncate:
        bu = (exact * Decimal(100)).to_integral_value(ROUND_DOWN) / Decimal(100)
    else:
        bu = exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    c = format_credits(credits)
    b = format_credits(bu)
    if cal == "semester":
        reason = f"Your {c}-credit semester course counts as {b} BU credits (semester credits count one for one)."
    elif cal == "quarter":
        reason = f"Your {c}-credit quarter course converts to {b} BU credits because BU counts a quarter credit as two-thirds of a semester credit."
    else:
        reason = f"Your {c}-credit {cal} course converts to {b} BU credits ({format_credits(ratio.numerator)}/{format_credits(ratio.denominator)} of its credits)."
    if ratio.confirmed:
        return CreditConversionResult(bu, False, reason)
    return CreditConversionResult(bu, True, reason + f" This conversion ratio for {cal} credits has not been confirmed with BU, so a person will check it.")

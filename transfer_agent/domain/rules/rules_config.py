"""Every number a rule uses, in one place. Defaults match the seed rows of the table rule_settings."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from transfer_agent.domain.rules.credit_conversion import try_parse_decimal, try_parse_int


class CreditRounding(Enum):
    Truncate = 0
    Round = 1


@dataclass(frozen=True, slots=True)
class CreditRatio:
    """credits x numerator / denominator. Confirmed = stated in the brief or confirmed by BU; otherwise it is an assumption
    and the engine sends anything that depends on it to a person."""

    numerator: Decimal
    denominator: Decimal
    confirmed: bool


@dataclass(frozen=True, slots=True)
class TermStart:
    month: int
    day: int
    confirmed: bool


@dataclass(frozen=True, slots=True)
class ProgramRulesConfig:
    """Numbers for the program rules (source: the BU workbook, sheet Programs)."""

    bu_only_marker: str                        # a BU course whose requirement type contains this text cannot be transferred (Group C)
    economics_program: str
    economics_upper_level_from: int            # 200: EC 2xx and above
    economics_upper_transfer_max: int          # 4 courses transferred after matriculation
    biology_program: str
    biology_intro_courses: Sequence[str]       # BI 107, BI 108
    biology_beyond_intro_min_at_bu: int        # 5 courses must be taken at BU
    biology_beyond_intro_total: int | None     # BI courses beyond the intro pair the degree has; None until known, so no breach can be computed


ProgramRulesConfig.DEFAULT = ProgramRulesConfig("BU only", "Economics", 200, 4, "Biology", ["BI 107", "BI 108"], 5, None)  # type: ignore[attr-defined]


@dataclass(frozen=True, slots=True)
class RulesConfig:
    rounding: CreditRounding
    ratios: Mapping[str, CreditRatio]        # keyed by academic calendar: semester, quarter, trimester
    minimum_grade: str                       # the lowest letter that counts: "C"
    deadline_months: int
    reminder_days: Sequence[int]
    term_starts: Mapping[str, TermStart]     # fall, spring, summer, winter
    hub_note: str
    programs: ProgramRulesConfig

    @staticmethod
    def from_settings(rows: Iterable[tuple[str, str, bool]]) -> "RulesConfig":
        """Builds a config from rule_settings rows (key, value, confirmed); any key that is missing or unreadable keeps its default."""
        return from_settings(rows)


RulesConfig.DEFAULT = RulesConfig(  # type: ignore[attr-defined]
    CreditRounding.Truncate,
    {
        "semester": CreditRatio(Decimal(1), Decimal(1), True),
        "quarter": CreditRatio(Decimal(2), Decimal(3), True),       # the brief: a quarter credit is two-thirds of a semester credit
        "trimester": CreditRatio(Decimal(2), Decimal(3), False),    # assumption: confirm with BU
    },
    "C",
    12,
    [60, 30, 7],
    {
        "fall": TermStart(9, 1, False),      # assumptions: confirm the exact start dates with BU
        "spring": TermStart(1, 15, False),
        "summer": TermStart(5, 15, False),
        "winter": TermStart(1, 1, False),
    },
    "Note: transfer courses do not earn BU Hub units or count toward your BU GPA.",
    ProgramRulesConfig.DEFAULT,  # type: ignore[attr-defined]
)

DEFAULT = RulesConfig.DEFAULT  # type: ignore[attr-defined]
DEFAULT_PROGRAMS = ProgramRulesConfig.DEFAULT  # type: ignore[attr-defined]


def from_settings(rows: Iterable[tuple[str, str, bool]]) -> RulesConfig:
    mapping = {r[0].strip().lower(): r for r in rows}
    d = DEFAULT

    ratios = dict(d.ratios)
    for calendar in d.ratios:
        r = mapping.get(f"credits.ratio.{calendar}")
        if r is not None:
            f = _parse_fraction(r[1])
            if f is not None:
                ratios[calendar] = CreditRatio(f[0], f[1], r[2])

    starts = dict(d.term_starts)
    for term in d.term_starts:
        r = mapping.get(f"term.start.{term}")
        if r is not None:
            md = _parse_month_day(r[1])
            if md is not None:
                starts[term] = TermStart(md[0], md[1], r[2])

    rounding_row = mapping.get("credits.rounding")
    rounding = CreditRounding.Round if rounding_row is not None and rounding_row[1].strip().lower() == "round" else CreditRounding.Truncate

    min_row = mapping.get("grade.minimum")
    minimum = min_row[1].strip().upper() if min_row is not None and min_row[1].strip() != "" else d.minimum_grade

    months_row = mapping.get("deadline.months")
    months = d.deadline_months
    if months_row is not None:
        m = try_parse_int(months_row[1])
        if m is not None and m > 0:
            months = m

    days_row = mapping.get("deadline.reminder_days")
    days = d.reminder_days
    if days_row is not None:
        parsed = _parse_days(days_row[1])
        days = parsed if parsed is not None else d.reminder_days

    hub_row = mapping.get("hub.note")
    hub = hub_row[1].strip() if hub_row is not None and hub_row[1].strip() != "" else d.hub_note

    return RulesConfig(rounding, ratios, minimum, months, days, starts, hub, _programs_from(mapping, d.programs))


def _split_list(value: str) -> list[str]:
    parts = (p.strip() for p in value.split(","))
    return [p for p in parts if p != ""]


def _programs_from(mapping: Mapping[str, tuple[str, str, bool]], d: ProgramRulesConfig) -> ProgramRulesConfig:
    def text(key: str, fallback: str) -> str:
        r = mapping.get(key)
        return r[1].strip() if r is not None and r[1].strip() != "" else fallback

    def optional_whole(key: str, fallback: int | None) -> int | None:
        r = mapping.get(key)
        if r is not None:
            n = try_parse_int(r[1])
            if n is not None and n > 0:
                return n
        return fallback

    def whole(key: str, fallback: int) -> int:
        result = optional_whole(key, fallback)
        return result if result is not None else fallback

    ic = mapping.get("program.biology.intro_courses")
    intro = _split_list(ic[1]) if ic is not None else []
    return ProgramRulesConfig(
        text("program.group_c.marker", d.bu_only_marker),
        text("program.economics.name", d.economics_program),
        whole("program.economics.upper_level_from", d.economics_upper_level_from),
        whole("program.economics.upper_transfer_max", d.economics_upper_transfer_max),
        text("program.biology.name", d.biology_program),
        intro if len(intro) > 0 else d.biology_intro_courses,
        whole("program.biology.beyond_intro_min_at_bu", d.biology_beyond_intro_min_at_bu),
        optional_whole("program.biology.beyond_intro_total", d.biology_beyond_intro_total),
    )


def _parse_fraction(v: str) -> tuple[Decimal, Decimal] | None:
    parts = v.split("/")
    if len(parts) == 2:
        n = try_parse_decimal(parts[0])
        den = try_parse_decimal(parts[1])
        if n is not None and den is not None and n > 0 and den > 0:
            return n, den
    whole = try_parse_decimal(v)
    return (whole, Decimal(1)) if whole is not None and whole > 0 else None


def _parse_month_day(v: str) -> tuple[int, int] | None:
    parts = v.split("-")
    if len(parts) == 2:
        month = try_parse_int(parts[0])
        day = try_parse_int(parts[1])
        if month is not None and day is not None and 1 <= month <= 12 and 1 <= day <= 28:
            return month, day
    return None


def _parse_days(v: str) -> list[int] | None:
    days = []
    for x in _split_list(v):
        n = try_parse_int(x)
        days.append(n if n is not None and n > 0 else -1)
    return days if len(days) > 0 and all(n > 0 for n in days) else None

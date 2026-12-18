"""The brief: transfer credit must be evaluated within one year of the start term (start_term + 1 year), with reminders at 60/30/7 days."""
from __future__ import annotations

import calendar as _calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from transfer_agent.domain.rules.rules_config import RulesConfig


@dataclass(frozen=True, slots=True)
class DeadlineStatus:
    """approximate = the term start date is an assumption (not yet confirmed with BU), so the deadline can be a few weeks off."""

    term_start: date
    deadline: date
    days_remaining: int
    passed: bool
    approximate: bool
    reminder_dates: list[date]


_TERM = re.compile(
    r"\b(?P<season>fall|spring|summer|winter)\b\D{0,12}(?P<year>\d{4})|(?P<year2>\d{4})\D{0,12}\b(?P<season2>fall|spring|summer|winter)\b",
    re.IGNORECASE)


def add_months(d: date, months: int) -> date:
    """DateOnly.AddMonths: the day is clamped to the length of the target month."""
    index = d.year * 12 + (d.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(d.day, _calendar.monthrange(year, month)[1])
    return date(year, month, day)


def term_start_date(start_term: str | None, config: RulesConfig) -> tuple[date | None, bool]:
    """"Fall 2026" and "2026 Fall" are both understood. Anything else is None: no deadline is invented.
    Returns (start date or None, confirmed)."""
    if start_term is None or start_term.strip() == "":
        return None, False
    m = _TERM.search(start_term)
    if m is None:
        return None, False

    season = (m.group("season") if m.group("season") is not None else m.group("season2")).lower()
    year = int(m.group("year") if m.group("year") is not None else m.group("year2"))
    start = config.term_starts.get(season)
    if start is None or year < 1900 or year > 2200:
        return None, False

    return date(year, start.month, start.day), start.confirmed


def status(start_term: str | None, today: date, config: RulesConfig) -> DeadlineStatus | None:
    start, confirmed = term_start_date(start_term, config)
    if start is None:
        return None
    deadline = add_months(start, config.deadline_months)
    return DeadlineStatus(
        start, deadline, (deadline - today).days, today > deadline, not confirmed,
        [deadline - timedelta(days=d) for d in sorted(config.reminder_days, reverse=True)])

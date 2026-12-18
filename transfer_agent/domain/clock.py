"""Injectable time source (the Python counterpart of .NET TimeProvider)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


class Clock:
    """The real clock: UTC-aware now(), and today() as the UTC date."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def today(self) -> date:
        return self.now().date()


class OffsetClock(Clock):
    """A clock shifted from a base clock by a fixed offset. For tests and demos."""

    def __init__(self, offset: timedelta = timedelta(0), base: Clock | None = None) -> None:
        self._offset = offset
        self._base = base if base is not None else Clock()

    def now(self) -> datetime:
        return self._base.now() + self._offset


class FixedClock(Clock):
    """A clock that always returns the same instant (naive values are taken as UTC)."""

    def __init__(self, instant: datetime) -> None:
        self._instant = instant if instant.tzinfo is not None else instant.replace(tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._instant

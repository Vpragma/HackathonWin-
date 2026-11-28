"""Время проекта: один часовой пояс и часы, которые в тестах можно остановить.

Минск живёт по UTC+3 без перехода на летнее время, поэтому пояс задан смещением: на Windows нет системной
базы поясов, а лишняя зависимость ради одного смещения не нужна.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from typing import Protocol

MINSK = timezone(timedelta(hours=3), name="Europe/Minsk")


class Clock(Protocol):
    """Источник времени. Сервисы получают его параметром, а не зовут datetime.now() напрямую."""

    def now(self) -> datetime: ...

    def today(self) -> date: ...


class SystemClock:
    """Настоящее время, пояс Минска."""

    def now(self) -> datetime:
        return datetime.now(UTC).astimezone(MINSK)

    def today(self) -> date:
        return self.now().date()


class FixedClock:
    """Остановленные часы для тестов и повторяемых сценариев. Время двигается только командой."""

    def __init__(self, moment: datetime | str = "2026-11-28T12:00:00+03:00") -> None:
        if isinstance(moment, str):
            moment = datetime.fromisoformat(moment)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=MINSK)
        self._now = moment.astimezone(MINSK)

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def advance(self, **kwargs: float) -> datetime:
        """Сдвинуть время: clock.advance(minutes=6)."""
        self._now = self._now + timedelta(**kwargs)
        return self._now

    def set(self, moment: datetime | str) -> datetime:
        self.__init__(moment)
        return self._now

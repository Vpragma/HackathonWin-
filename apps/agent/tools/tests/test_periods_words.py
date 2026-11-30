"""Периоды словами, которые не разбирались (haiku-5: «понял» терял на них реплики) — один класс, разбор кодом."""

from __future__ import annotations

from datetime import date

import pytest

from apps.agent.tools.periods import resolve_period

TODAY = date(2026, 11, 25)  # среда


@pytest.mark.parametrize(
    ("phrase", "first", "last"),
    [
        ("поступления за ноябрь прошлого года", date(2025, 11, 1), date(2025, 11, 30)),
        ("выпіска за кастрычнік", date(2026, 10, 1), date(2026, 10, 31)),
        ("куда ушли деньги за последние три дня", date(2026, 11, 23), TODAY),
        ("расходы в прошлом квартале", date(2026, 7, 1), date(2026, 9, 30)),
        ("операции на той неделе", date(2026, 11, 16), date(2026, 11, 22)),
        ("траты за позапрошлый месяц", date(2026, 9, 1), date(2026, 9, 30)),
        ("траты за выходные", date(2026, 11, 21), date(2026, 11, 22)),
        ("на этой неделе", date(2026, 11, 23), TODAY),
        ("за квартал", date(2026, 10, 1), TODAY),
    ],
)
def test_period_words(phrase, first, last):
    p = resolve_period(phrase, TODAY)
    assert (p.date_from, p.date_to, p.explicit) == (first, last, True), p

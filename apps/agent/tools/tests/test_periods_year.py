"""Период с годом: «за январь 2019» — это январь 2019-го, а не январь этого года (находка круга граничных фраз)."""

from __future__ import annotations

from datetime import date

import pytest

from apps.agent.tools.periods import resolve_period
from apps.agent.tools.wave2.common import target_date

TODAY = date(2026, 11, 25)


@pytest.mark.parametrize(
    ("text", "a", "b"),
    [
        ("Сколько ушло на аренду за январь 2019?", date(2019, 1, 1), date(2019, 1, 31)),
        ("Выписка за февраль 2024", date(2024, 2, 1), date(2024, 2, 29)),
        ("операции в мае 2025 года", date(2025, 5, 1), date(2025, 5, 31)),
        ("за ноябрь 2026", date(2026, 11, 1), date(2026, 11, 25)),  # текущий месяц — по сегодня
        ("за 2025 год", date(2025, 1, 1), date(2025, 12, 31)),
        ("в 2026 году", date(2026, 1, 1), date(2026, 11, 25)),
        # без года — как раньше: ближайший такой месяц в прошлом
        ("за октябрь", date(2026, 10, 1), date(2026, 10, 31)),
        ("за декабрь", date(2025, 12, 1), date(2025, 12, 31)),
    ],
)
def test_year_in_period_is_respected(text: str, a: date, b: date) -> None:
    period = resolve_period(text, TODAY)
    assert (period.date_from, period.date_to, period.explicit) == (a, b, True)


def test_sum_is_not_taken_for_a_year() -> None:
    """«за январь 2 000 рублей» — 2 000 здесь сумма, а не год: год — ровно четыре цифры подряд."""
    period = resolve_period("Сколько ушло за январь 2 000 рублей аренды", TODAY)
    assert period.date_from == date(2026, 1, 1)


def test_target_date_reads_the_year() -> None:
    assert target_date("Хватит ли денег до конца 2030 года?", None, TODAY) == date(2030, 12, 31)
    assert target_date("до конца года", None, TODAY) == date(2026, 12, 31)
    assert target_date("до конца месяца", None, TODAY) == date(2026, 11, 30)

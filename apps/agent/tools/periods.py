"""Периоды из речи человека («вчера», «в прошлом месяце», «за ноябрь») — точные даты считает код.

Помощник называет понятые даты в допущениях (docs/03, раздел 7): «“в прошлом месяце” — с 01.10.2026 по 31.10.2026».
"""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

MONTH_STEMS = [
    "январ",
    "феврал",
    "март",
    "апрел",
    "ма",
    "июн",
    "июл",
    "август",
    "сентябр",
    "октябр",
    "ноябр",
    "декабр",
]
DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


@dataclass(frozen=True)
class Period:
    date_from: date
    date_to: date
    phrase: str
    explicit: bool  # человек назвал период сам (иначе — значение по умолчанию)


# Р-51: эти слова можно понять по-разному — помощник спрашивает с вариантами, а не догадывается
AMBIGUOUS_RE = re.compile(
    r"(?:в|за)\s+последн\w*\s+месяц\w*|последн\w*\s+месяц\w*|(?<![а-яё])за\s+месяц(?![а-яё])"
    r"|(?:за|в)\s+последнее\s+время|(?<![а-яё])недавн\w*",
    re.IGNORECASE,
)


def ambiguous_phrase(text: str | None) -> str | None:
    """Неоднозначный период — так, как его написал человек («в последнем месяце»), или None."""
    m = AMBIGUOUS_RE.search((text or "").replace("ё", "е"))
    if m is None:
        return None
    start, end = m.span()
    return (text or "")[start:end]


def period_options(today: date) -> list[tuple[str, date, date]]:
    """Варианты для неоднозначного периода: этот месяц, прошлый месяц, последние 30 дней — с точными датами."""
    prev = today.replace(day=1) - timedelta(days=1)
    last_from, last_to = _month(prev.year, prev.month)
    return [
        ("current_month", today.replace(day=1), today),
        ("last_month", last_from, last_to),
        ("last_30_days", today - timedelta(days=29), today),
    ]


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def resolve_period(text: str | None, today: date, default_days: int = 30) -> Period:
    low = (text or "").lower().replace("ё", "е").strip()
    dates = [date(int(y), int(m), int(d)) for d, m, y in DATE_RE.findall(low)]
    if len(dates) >= 2:
        a, b = sorted(dates[:2])
        return Period(a, b, text or "", True)
    if len(dates) == 1:
        return Period(dates[0], dates[0], text or "", True)
    if "позавчера" in low:
        d = today - timedelta(days=2)
        return Period(d, d, "позавчера", True)
    if "вчера" in low:
        d = today - timedelta(days=1)
        return Period(d, d, "вчера", True)
    if "сегодня" in low:
        return Period(today, today, "сегодня", True)
    monday = today - timedelta(days=today.weekday())
    if "прошлой неделе" in low or "прошлую неделю" in low:
        start = monday - timedelta(days=7)
        return Period(start, start + timedelta(days=6), "на прошлой неделе", True)
    if "этой неделе" in low or "эту неделю" in low:
        return Period(monday, today, "на этой неделе", True)
    if "за неделю" in low:
        return Period(today - timedelta(days=6), today, "за неделю", True)
    if "последн" in low and "месяц" in low:
        return Period(today - timedelta(days=29), today, "за последний месяц", True)
    if "последн" in low and "недел" in low:
        return Period(today - timedelta(days=6), today, "за последнюю неделю", True)
    if "прошлом месяце" in low or "прошлый месяц" in low:
        prev = today.replace(day=1) - timedelta(days=1)
        a, b = _month(prev.year, prev.month)
        return Period(a, b, "в прошлом месяце", True)
    if "этом месяце" in low or "этот месяц" in low:
        return Period(today.replace(day=1), today, "в этом месяце", True)
    if "за месяц" in low:
        return Period(today - timedelta(days=29), today, "за месяц", True)
    if "квартал" in low:
        q_start_month = 3 * ((today.month - 1) // 3) + 1
        return Period(date(today.year, q_start_month, 1), today, "за квартал", True)
    if "за год" in low or "этом году" in low:
        return Period(date(today.year, 1, 1), today, "за год", True)
    for i, stem in enumerate(MONTH_STEMS, start=1):
        m = re.search(r"\b(?:за|в)\s+(" + stem + r"[а-я]*)(?:\s+(\d{4})(?!\d))?", low)
        if m and (stem != "ма" or m.group(1) in ("май", "мае", "мая")):
            if m.group(2):
                # год назван — берём его как есть: «за январь 2019» — это не январь этого года
                a, b = _month(int(m.group(2)), i)
                return Period(a, b if b <= today or a > today else today, m.group(0), True)
            year = today.year if i <= today.month else today.year - 1
            a, b = _month(year, i)
            return Period(a, min(b, today), m.group(0), True)
    m = re.search(r"\b(?:за|в)\s+(\d{4})\s*(?:год|г\b)", low)
    if m:
        year = int(m.group(1))
        a, b = date(year, 1, 1), date(year, 12, 31)
        return Period(a, b if b <= today or a > today else today, m.group(0), True)
    return Period(today - timedelta(days=default_days - 1), today, "период не назван", False)

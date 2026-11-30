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


# «за последние 30 дней», «за 2 недели», «в течение 3 месяцев» — период числом до сегодня
LAST_N_RE = re.compile(
    r"(?:за|последни[ех]|в\s+течени[еи])\s+(?:последни[ех]\s+)?(\d{1,3})\s+(дн\w*|ден\w*|недел\w*|месяц\w*)"
)


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def resolve_period(text: str | None, today: date, default_days: int = 30, *, future: bool = False) -> Period:
    """Период словами человека. По умолчанию — прошедший (выписка, траты). `future` — для того, что впереди
    (календарь обязательных платежей, сроки счетов): месяц без года — ближайший предстоящий, кроме двух
    только что прошедших («в октябре» в ноябре — прошлый октябрь), «в следующем месяце» — следующий."""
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
    m = LAST_N_RE.search(low)
    if m and "через" not in low:
        n = int(m.group(1))
        unit = m.group(2)
        days = n if unit.startswith(("дн", "ден")) else 7 * n if unit.startswith("недел") else 30 * n
        if 0 < days <= 3660:
            return Period(today - timedelta(days=days - 1), today, m.group(0), True)
    if "последн" in low and "месяц" in low:
        return Period(today - timedelta(days=29), today, "за последний месяц", True)
    if "последн" in low and "недел" in low:
        return Period(today - timedelta(days=6), today, "за последнюю неделю", True)
    if "прошлом месяце" in low or "прошлый месяц" in low:
        prev = today.replace(day=1) - timedelta(days=1)
        a, b = _month(prev.year, prev.month)
        return Period(a, b, "в прошлом месяце", True)
    if "следующ" in low and "месяц" in low:
        nxt = today.replace(day=28) + timedelta(days=4)
        a, b = _month(nxt.year, nxt.month)
        return Period(a, b, "в следующем месяце", True)
    if "этом месяце" in low or "этот месяц" in low:
        if future:
            return Period(today, _month(today.year, today.month)[1], "в этом месяце", True)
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
            if future:
                ahead = (i - today.month) % 12  # сколько месяцев вперёд до этого месяца
                if ahead <= 9:
                    year = today.year + (1 if i < today.month else 0)
                    a, b = _month(year, i)
                    return Period(a, b, m.group(0), True)
            year = today.year if i <= today.month else today.year - 1
            a, b = _month(year, i)
            return Period(a, min(b, today), m.group(0), True)
    m = re.search(r"\b(?:за|в)\s+(\d{4})\s*(?:год|г\b)", low)
    if m:
        year = int(m.group(1))
        a, b = date(year, 1, 1), date(year, 12, 31)
        return Period(a, b if b <= today or a > today else today, m.group(0), True)
    return Period(today - timedelta(days=default_days - 1), today, "период не назван", False)


# --- одна дата словами: «на 1 ноября», «на конец октября», «20.11», «вчера» (остаток на дату) -------------------
DAY_MONTH_RE = re.compile(r"(?<!\d)(\d{1,2})\s+(" + "|".join(MONTH_STEMS) + r")[а-я]*(?:\s+(\d{4}))?", re.IGNORECASE)
SHORT_DAY_RE = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?![\d.])")
EDGE_RE = re.compile(
    r"(конец|окончание|начало)\s+(прошлого\s+месяца|(" + "|".join(MONTH_STEMS) + r")[а-я]*)", re.IGNORECASE
)


def day_from_words(text: str | None, today: date) -> date | None:
    """Одна дата из слов человека: «на 1 ноября» — 01.11, «на конец октября» — 31.10, «20.11» — 20.11, «вчера».
    Год не назван — ближайший прошедший. Будущее не берём: остаток бывает только на прошедший день."""
    low = (text or "").lower().replace("ё", "е")
    if not low.strip():
        return None

    def past(year: int | None, month: int, day: int) -> date | None:
        y = year or today.year
        try:
            d = date(y, month, day)
        except ValueError:
            return None
        if year is None and d > today:
            d = date(y - 1, month, min(day, monthrange(y - 1, month)[1]))
        return d if d <= today else None

    if m := EDGE_RE.search(low):
        if m.group(2).startswith("прошлого"):
            last = today.replace(day=1) - timedelta(days=1)
            return last if m.group(1).startswith(("конец", "оконч")) else last.replace(day=1)
        month = next(i for i, stem in enumerate(MONTH_STEMS, start=1) if m.group(3).startswith(stem))
        year = today.year if month <= today.month else today.year - 1
        a, b = _month(year, month)
        return min(b, today) if m.group(1).startswith(("конец", "оконч")) else a
    if m := DAY_MONTH_RE.search(low):
        month = next(i for i, stem in enumerate(MONTH_STEMS, start=1) if m.group(2).startswith(stem))
        return past(int(m.group(3)) if m.group(3) else None, month, int(m.group(1)))
    if m := SHORT_DAY_RE.search(low):
        month = int(m.group(2))
        if 1 <= month <= 12:
            return past(int(m.group(3)) if m.group(3) else None, month, int(m.group(1)))
    if "позавчера" in low:
        return today - timedelta(days=2)
    if "вчера" in low:
        return today - timedelta(days=1)
    return None

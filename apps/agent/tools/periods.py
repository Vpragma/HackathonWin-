"""Периоды из речи человека («вчера», «в прошлом месяце», «за ноябрь») — точные даты считает код.

Помощник называет понятые даты в допущениях (docs/03, раздел 7): «“в прошлом месяце” — с 01.10.2026 по 31.10.2026».
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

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


# месяцы по-белорусски («выпіска за кастрычнік», «у лістападзе»): «і» и «ў» сравниваются как «и» и «у»
BY_MONTH_STEMS = [
    "студзен",
    "лют",
    "сакавик",
    "красавик",
    "травен",
    "чэрвен",
    "липен",
    "жнивен",
    "верас",
    "кастрычник",
    "листапад",
    "снеж",
]

# числа словами в «за последние три дня»
NUM_WORDS = {
    "один": 1, "одну": 1, "одни": 1, "пару": 2, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
    "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "четырнадцать": 14, "пятнадцать": 15, "тридцать": 30,
}  # fmt: skip

# «за последние 30 дней», «за 2 недели», «за последние три дня», «в течение 3 месяцев» — период числом до сегодня
LAST_N_RE = re.compile(
    r"(?:за|последни[ех]|в\s+течени[еи])\s+(?:последни[ех]\s+)?(\d{1,3}|" + "|".join(NUM_WORDS) + r")\s+"
    r"(дн\w*|ден\w*|недел\w*|месяц\w*)"
)


def _month(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


# «за всё время», «за всю историю», «с самого начала», «вообще за всё» — весь срок данных банка (docs/19, пункт 6).
# Начало — заведомо раньше любых данных; операция показывает человеку настоящие даты первой и последней операции.
ALL_TIME_RE = re.compile(
    r"(?:за|на)\s+все\s+время|за\s+всю\s+(?:историю|жизнь)|за\s+весь\s+(?:срок|период|час)|с\s+самого\s+начала"
    r"|с\s+начала\s+времен|вообще\s+за\s+все|за\s+все\s+(?:годы|месяцы)|когда[\s-]?либо|за\s+увесь\s+час|"
    r"за\s+усе\s+час|с\s+открытия\s+счета|все\s+время"
)
ALL_TIME_YEARS = 5


def is_all_time(text: str | None) -> bool:
    low = (text or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    return bool(ALL_TIME_RE.search(low))


def all_time(today: date, phrase: str = "за всё время") -> Period:
    return Period(date(today.year - ALL_TIME_YEARS, 1, 1), today, phrase, True)


# «за осень», «этим летом», «прошлой зимой» — три месяца времени года; начатое — до сегодня
SEASON_RE = re.compile(
    r"(?<![а-я])(?:(?:за|на|в)\s+(?:(?P<prev>прошл\w+|минул\w+|предыдущ\w+)\s+|эт\w+\s+|гэт\w+\s+|всю\s+|все\s+|весь\s+)?(?P<a>осень|восень|лето|лета|зиму|весну|вясну)|"
    r"(?:(?P<prev2>прошл\w+|минул\w+)\s+|эт\w+\s+|гэт\w+\s+)?(?P<b>осенью|восенню|летом|летам|зимой|весной|вясной))(?![а-я])"
)
SEASONS = {"осен": 9, "восе": 9, "лет": 6, "зим": 12, "весн": 3, "вясн": 3}


def season(text: str, today: date) -> Period | None:
    m = SEASON_RE.search(text)
    if m is None:
        return None
    word = m.group("a") or m.group("b")
    first = next(month for stem, month in SEASONS.items() if word.startswith(stem))
    year = today.year if date(today.year, first, 1) <= today else today.year - 1
    if m.group("prev") or m.group("prev2"):
        year -= 1
    start = date(year, first, 1)
    last = first + 2
    end = _month(year, last)[1] if last <= 12 else _month(year + 1, last - 12)[1]
    return Period(start, min(end, today), m.group(0).strip(), True)


def resolve_period(text: str | None, today: date, default_days: int = 30, *, future: bool = False) -> Period:
    """Период словами человека. По умолчанию — прошедший (выписка, траты). `future` — для того, что впереди
    (календарь обязательных платежей, сроки счетов): месяц без года — ближайший предстоящий, кроме двух
    только что прошедших («в октябре» в ноябре — прошлый октябрь), «в следующем месяце» — следующий."""
    low = (text or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у").strip()
    if is_all_time(low):
        return all_time(today)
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
    if not future and (found := season(low, today)) is not None:
        return found
    monday = today - timedelta(days=today.weekday())
    if re.search(r"(?<![а-я])(прошлой\s+неделе|прошлую\s+неделю|той\s+неделе|ту\s+неделю)", low):
        # «на той неделе» в разговоре — прошлая неделя («этой неделе» сюда не попадает: граница слова)
        start = monday - timedelta(days=7)
        return Period(start, start + timedelta(days=6), "на прошлой неделе", True)
    if "выходн" in low:
        # «за выходные»: эти, если сегодня суббота или воскресенье, иначе прошедшие
        saturday = monday + timedelta(days=5)
        if today < saturday:
            saturday -= timedelta(days=7)
        return Period(saturday, min(saturday + timedelta(days=1), today), "за выходные", True)
    if "этой неделе" in low or "эту неделю" in low:
        return Period(monday, today, "на этой неделе", True)
    if "за неделю" in low:
        return Period(today - timedelta(days=6), today, "за неделю", True)
    if re.search(r"пол\s*года|полгод\w*|полугод\w*|паугод\w*|пау\s+года|шесть\s+месяцев|6\s+месяцев", low):
        # «за полгода», «за последние полгода» — шесть последних месяцев целиком, считая текущий (как в отчётах)
        month, year = today.month - 5, today.year
        if month < 1:
            month, year = month + 12, year - 1
        return Period(date(year, month, 1), today, "за полгода", True)
    m = LAST_N_RE.search(low)
    if m and "через" not in low:
        n = int(m.group(1)) if m.group(1).isdigit() else NUM_WORDS[m.group(1)]
        unit = m.group(2)
        days = n if unit.startswith(("дн", "ден")) else 7 * n if unit.startswith("недел") else 30 * n
        if 0 < days <= 3660:
            return Period(today - timedelta(days=days - 1), today, m.group(0), True)
    if "последн" in low and "месяц" in low:
        return Period(today - timedelta(days=29), today, "за последний месяц", True)
    if "последн" in low and "недел" in low:
        return Period(today - timedelta(days=6), today, "за последнюю неделю", True)
    if "позапрошл" in low and "месяц" in low:
        prev = (today.replace(day=1) - timedelta(days=1)).replace(day=1) - timedelta(days=1)
        a, b = _month(prev.year, prev.month)
        return Period(a, b, "в позапрошлом месяце", True)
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
        q_start = date(today.year, q_start_month, 1)
        if "прошл" in low:
            prev_end = q_start - timedelta(days=1)
            prev_start = date(prev_end.year, 3 * ((prev_end.month - 1) // 3) + 1, 1)
            return Period(prev_start, prev_end, "в прошлом квартале", True)
        return Period(q_start, today, "за квартал", True)
    if re.search(r"за\s+(?:весь\s+)?(?:прошл\w+|минул\w+)\s+год(?!у)|в\s+прошлом\s+году|у\s+минулым\s+годзе", low) and not re.search(
        r"(?:" + "|".join(MONTH_STEMS) + r")[а-я]*\s+(?:прошл|минул)", low
    ):
        return Period(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31), "за прошлый год", True)
    if re.search(r"за\s+(?:весь\s+)?(?:этот\s+|текущий\s+|цел\w+\s+|гэты\s+)?год(?![а-я])|этом\s+году|с\s+начала\s+(?:этого\s+)?года|гэтым\s+годзе", low):
        return Period(date(today.year, 1, 1), today, "за год", True)
    back = 2 if "позапрошл" in low and "год" in low else 1 if "прошл" in low and "год" in low else 0
    for i, stem in [*enumerate(MONTH_STEMS, start=1), *enumerate(BY_MONTH_STEMS, start=1)]:
        m = re.search(r"\b(?:за|в|у)\s+(" + stem + r"[а-я]*)(?:\s+(\d{4})(?!\d))?", low)
        if m and (stem != "ма" or m.group(1) in ("май", "мае", "мая")):
            if m.group(2):
                # год назван — берём его как есть: «за январь 2019» — это не январь этого года
                a, b = _month(int(m.group(2)), i)
                return Period(a, b if b <= today or a > today else today, m.group(0), True)
            if back:
                # «за ноябрь прошлого года» — тот месяц год (или два) назад, целиком
                a, b = _month(today.year - back, i)
                return Period(a, b, m.group(0), True)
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

"""Общее для операций «Деньги под контролем»: тексты, периоды, названия категорий и месяцев, факты.

Считает банк (apps/common/moneylogic.py через слой доступа). Здесь — только слова: какой текст и какие факты
положить в ответ. Каждое число в строке ответа — факт с источником (Р-17).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.tools.context import OpContext
from apps.agent.tools.periods import Period, all_time, is_all_time
from apps.agent.tools.wave2.common import period_of
from apps.common import moneylogic as ml
from apps.common.money import Currency, format_date, format_money

D = Decimal
Z = Decimal("0.00")
NUMBER_WORDS = {
    "два": 2, "две": 2, "двух": 2, "три": 3, "трех": 3, "тры": 3, "четыре": 4, "четырех": 4, "пять": 5, "пяти": 5,
    "шесть": 6, "шести": 6, "девять": 9, "двенадцать": 12,
}  # fmt: skip
SEASON_START = {"зим": 12, "весн": 3, "лет": 6, "осен": 9, "восен": 9, "вясн": 3}
MONTH_STEMS = ["январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр"]
MONTHS_RE = re.compile(r"(?:за|последни[ех]|апошн\w+)\s+(?:последни[ех]\s+)?(\d{1,2}|[а-я]+)\s+месяц")


def mt(key: str, **values: Any) -> str:
    return texts.t(f"money.{key}", **values)


def mlabel(key: str, **values: Any) -> str:
    return texts.t(f"money.labels.{key}", **values)


def money(amount: Decimal, currency: Currency | str = Currency.BYN) -> str:
    return format_money(amount, currency)


def category(key: str) -> str:
    """Название категории расходов для человека: «Продукты». Незнакомая — «Прочее»."""
    return texts.t_or(f"money.categories.{key}", texts.t("money.categories.other"))


def category_lower(key: str) -> str:
    """В середине фразы: «на продукты», «на кафе и рестораны»."""
    return texts.t_or(f"money.categories_on.{key}", category(key).lower())


def month_name(key: str, *, with_year: bool = True) -> str:
    """«2026-10» → «октябрь 2026»."""
    year, month = key.split("-")
    name = texts.node("money.months")[int(month) - 1]
    return f"{name} {year}" if with_year else str(name)


def season_name(key: str) -> str:
    """«2026-autumn» → «осень 2026»."""
    year, season = key.split("-")
    return f"{texts.t(f'money.seasons.{season}')} {year}"


def group_title(group_by: str, key: str) -> str:
    if group_by == "category":
        return category(key)
    if group_by == "month":
        return cap(month_name(key))
    if group_by == "season":
        return cap(season_name(key))
    return key


def short_title(title: str) -> str:
    """«Бизнес-карта «Поездки»» → «Поездки»: имя в кавычках — то, как карту называет человек."""
    m = re.search(r"«([^«»]+)»", title)
    return m.group(1).strip() if m else title.strip()


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def percent(value: Decimal | int) -> str:
    """«41,1» — без знака процента: знак ставит шаблон."""
    text = f"{value}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _norm(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def money_period(ctx: OpContext, phrase: str | None, date_from: date | None, date_to: date | None,
                 default_months: int = 3) -> Period:  # fmt: skip
    """Период для отчётов по деньгам: «за три месяца», «за полгода», «с лета», «с марта» — календарными месяцами;
    остальное разбирает общий разбор периодов. Не сказано — последние `default_months` месяцев, как допущение."""
    today = ctx.today
    if is_all_time(phrase) or is_all_time(ctx.session.message):
        # «за всё время» — весь срок данных, какие бы даты ни передала модель
        return all_time(today)
    if date_from or date_to:
        return period_of(ctx, phrase, date_from, date_to)
    low = _norm(phrase or "")
    months: int | None = None
    said = (phrase or "").strip()
    if m := re.search(r"(за\s+)?(полгода|паугода|полугод\w*)", low):
        months, said = 6, m.group(0)
    elif m := MONTHS_RE.search(low):
        word = m.group(1)
        months = int(word) if word.isdigit() else NUMBER_WORDS.get(word)
        said = m.group(0)
    if months:
        start = ml.add_months(ml.month_start(today), -(months - 1))
        return Period(start, today, said, True)
    if m := re.search(r"\bс\s+(начала\s+года|прошл\w+\s+года|[а-я]+)", low):
        word, said = m.group(1), m.group(0)
        if word.startswith("начала"):
            return Period(date(today.year, 1, 1), today, said, True)
        if word.startswith("прошл"):
            return Period(date(today.year - 1, 1, 1), today, said, True)
        for stem, month in SEASON_START.items():
            if word.startswith(stem):
                start = date(today.year, month, 1)
                if start > today:
                    start = date(today.year - 1, month, 1)
                return Period(start, today, said, True)
        for i, stem in enumerate(MONTH_STEMS, start=1):
            if word.startswith(stem) and (stem != "ма" or word in ("мая", "май")):
                start = date(today.year, i, 1)
                if start > today:
                    start = date(today.year - 1, i, 1)
                return Period(start, today, said, True)
    period = period_of(ctx, phrase, None, None) if phrase and phrase.strip() else None
    if period is not None and period.explicit:
        return period
    start = ml.add_months(ml.month_start(today), -(default_months - 1))
    return Period(start, today, mt(f"period.default_{default_months}"), False)


def period_text(period: Period) -> dict[str, str]:
    return {"date_from": format_date(period.date_from), "date_to": format_date(period.date_to)}


def period_facts(ctx: OpContext, date_from: date, date_to: date, event: str | None = None) -> list[str]:
    """Границы периода — тоже факты: даты в строке ответа сверяются с ними (Р-17)."""
    source = "bank" if event else "calc"
    a = ctx.facts.date(mlabel("period_from"), date_from, step=ctx.step_id, event=event, source=source)
    b = ctx.facts.date(mlabel("period_to"), date_to, step=ctx.step_id, event=event, source=source)
    return [a.id, b.id]


def fact_money(ctx: OpContext, label: str, amount: Decimal, event: str | None, *, calc: bool = False,
               derived: list[str] | None = None, formula: str | None = None) -> Any:  # fmt: skip
    return ctx.facts.money(label, ml.q(amount), Currency.BYN, step=ctx.step_id, event=event,
                           source="calc" if calc else "bank", derived_from=derived or [], formula=formula)  # fmt: skip


def fact_count(ctx: OpContext, label: str, n: int, event: str | None) -> Any:
    return ctx.facts.count(label, n, step=ctx.step_id, event=event)


def fact_date(ctx: OpContext, label: str, value: date, event: str | None) -> Any:
    return ctx.facts.date(label, value, step=ctx.step_id, event=event)


def fact_text(ctx: OpContext, label: str, value: str, event: str | None) -> Any:
    return ctx.facts.text(label, value, step=ctx.step_id, event=event)


def fact_month(ctx: OpContext, key: str, event: str | None) -> str:
    """Месяц («2026-10» → «октябрь 2026») как факт: год в строке ответа тоже сверяется."""
    name = season_name(key) if key.split("-")[1].isalpha() else month_name(key)
    return ctx.facts.text(mlabel("month"), name, step=ctx.step_id, event=event, raw=key).id


def dec(value: Any) -> Decimal:
    return ml.q(D(str(value)))

"""Деньги, суммы и даты — одна реализация на весь проект.

Правила (CLAUDE.md, «Неприкосновенное»):
- деньги считает код в Decimal, не модель и не float;
- в JSON сумма — строка с двумя знаками после точки: "1250.00";
- человеку сумма показывается как «1 250,00 BYN», дата — как «20.11.2026».
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

CENT = Decimal("0.01")

# Неразрывный пробел (U+00A0): между разрядами и перед кодом валюты. Сумма не рвётся на две строки ни в чате,
# ни в интерфейсе. Интерфейс форматирует так же. Сравнивать строки с суммами — через normalize_spaces().
NBSP = "\u00a0"
THOUSANDS_SEP = NBSP
DECIMAL_SEP = ","


def normalize_spaces(text: str) -> str:
    """Привести все виды пробелов к обычному: для сравнения строк, сверки чисел и тестов."""
    return text.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2009", " ")


class Currency(StrEnum):
    """Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет."""

    BYN = "BYN"
    USD = "USD"
    EUR = "EUR"
    RUB = "RUB"


# Только цифры 0–9: \d в Python пропустил бы и цифры других алфавитов.
_PLAIN_DECIMAL_RE = re.compile(r"^[+-]?[0-9]+(\.[0-9]+)?$")


def to_decimal(value: Any) -> Decimal:
    """Привести значение к Decimal. float запрещён: он теряет копейки."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError("Сумма не может быть логическим значением")
    if isinstance(value, float):
        raise TypeError("Сумма не может быть float: передай строку или Decimal")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        text = value.strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", "").replace(",", ".")
        # Только обычная десятичная запись: «1e3», «NaN», «Infinity» суммой не считаются (ошибка BUG-004).
        if not _PLAIN_DECIMAL_RE.match(text):
            raise ValueError(f"Не похоже на сумму: {value!r}")
        try:
            return Decimal(text)
        except InvalidOperation as exc:
            raise ValueError(f"Не похоже на сумму: {value!r}") from exc
    raise TypeError(f"Не могу превратить в сумму: {type(value).__name__}")


def q(value: Any) -> Decimal:
    """Округлить до копеек. Единственное место, где в проекте округляются деньги."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _validate_money(value: Any) -> Decimal:
    try:
        amount = to_decimal(value)
    except TypeError as exc:
        # Pydantic превращает в ошибку проверки только ValueError; TypeError уронил бы сервис с кодом 500.
        raise ValueError(str(exc)) from exc
    if not amount.is_finite():
        raise ValueError("Сумма должна быть конечным числом")
    if amount != amount.quantize(CENT):
        raise ValueError("В сумме не больше двух знаков после запятой")
    return amount.quantize(CENT)


def _serialize_money(value: Decimal) -> str:
    return f"{value:.2f}"


# Тип для полей с деньгами в моделях Pydantic: внутри Decimal, в JSON — строка "1250.00".
Money = Annotated[
    Decimal,
    BeforeValidator(_validate_money),
    PlainSerializer(_serialize_money, return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+\.\d{2}$", "examples": ["1250.00"]}),
]


def _serialize_rate(value: Decimal) -> str:
    return format(value, "f")


# Курсы, проценты и прочие неденежные дроби: Decimal внутри, строка в JSON, без округления до копеек.
def _validate_rate(value: Any) -> Decimal:
    try:
        rate = to_decimal(value)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc
    if not rate.is_finite():
        raise ValueError("Значение должно быть конечным числом")
    return rate


Rate = Annotated[
    Decimal,
    BeforeValidator(_validate_rate),
    PlainSerializer(_serialize_rate, return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+(\.\d+)?$", "examples": ["3.2450"]}),
]


def format_amount(value: Any) -> str:
    """1250 → «1 250,00» (между разрядами — неразрывный пробел). Без валюты."""
    amount = q(value)
    sign = "-" if amount < 0 else ""
    whole, _, frac = f"{abs(amount):.2f}".partition(".")
    groups: list[str] = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    return f"{sign}{THOUSANDS_SEP.join(groups)}{DECIMAL_SEP}{frac}"


def format_money(value: Any, currency: Currency | str = Currency.BYN) -> str:
    """1250 → «1 250,00 BYN» (пробелы неразрывные)."""
    code = currency.value if isinstance(currency, Currency) else str(currency)
    return f"{format_amount(value)}{NBSP}{code}"


def format_date(value: date | datetime) -> str:
    """Дата для человека: «20.11.2026»."""
    return value.strftime("%d.%m.%Y")


def format_datetime(value: datetime) -> str:
    """Дата и время для человека: «20.11.2026 14:05»."""
    return value.strftime("%d.%m.%Y %H:%M")


_AMOUNT_RE = re.compile(r"^-?\d{1,3}(?:[  ]\d{3})*(?:[.,]\d{1,2})?$|^-?\d+(?:[.,]\d{1,2})?$")


def parse_amount(text: str) -> Decimal | None:
    """Разобрать сумму, как её пишет человек: «800», «1 250,00», «1250.5». Не сумма — None."""
    cleaned = text.strip()
    if not cleaned or not _AMOUNT_RE.match(cleaned):
        return None
    try:
        return q(cleaned)
    except (ValueError, TypeError):
        return None

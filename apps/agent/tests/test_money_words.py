"""Суммы словами человека (docs/13, раздел 2; находка корпуса 29.11: «две с половиной тысячи» стало 1 000)."""

from decimal import Decimal

import pytest

from apps.agent.core.intent import normalize_money
from apps.agent.core.money_words import find_amounts


@pytest.mark.parametrize(
    ("phrase", "amount"),
    [
        ("переведи белмебельторгу две с половиной тысячи за фурнитуру", "2500"),
        ("заплати ковалёву полторы тысячи за аренду", "1500"),
        ("заплати ковалёву полторы тыщи", "1500"),
        ("заплати ковалёву тыщу двести за аренду", "1200"),
        ("заплати ковалёву тысяча двести пятьдесят", "1250"),
        ("заплати ковалёву три тысячи пятьсот", "3500"),
        ("заплати ковалёву восемьсот за аренду", "800"),
        ("заплати ковалёву сто рублей за ключи", "100"),
        ("кинь ковалёву тыщу за аренду", "1000"),
        ("кинь ковалёву косарь за аренду", "1000"),
        ("скинь кавалеву пятихатку за аренду", "500"),
        ("переведи ковалёву 2 тыс за аренду", "2000"),
        ("переведи себе 2,5 тыс", "2500"),
        ("заплати ковалёву 1.5к за аренду", "1500"),
        ("заплати 2к ковалёву", "2000"),
        ("заплати ковалёву 800 рублей 50 копеек за аренду", "800.50"),
        ("заплаці кавалёву дзве тысячы за арэнду", "2000"),
        ("заплаці кавалёву пяцьсот", "500"),
    ],
)
def test_amount_words_become_digits(phrase: str, amount: str) -> None:
    text, notes = normalize_money(phrase)
    assert notes, f"сумма не понята: {phrase}"
    assert [v for _, v in notes] == [Decimal(amount)], notes
    assert amount.removesuffix(".00") in text.replace(",", ".")


@pytest.mark.parametrize(
    "phrase",
    [
        "один из счетов закрыт",
        "две карты потерял",
        "напомни через пять дней",
        "двадцать пятого числа плати аренду",
        "покажи три последние операции",
    ],
)
def test_not_money(phrase: str) -> None:
    _, notes = normalize_money(phrase)
    assert notes == [], notes


def test_words_need_money_talk() -> None:
    # без просьбы заплатить и без «рублей» слово-число — не сумма: «сколько было тысяча операций?» не платёж
    assert find_amounts("восемьсот")[0].value == Decimal(800)
    _, notes = normalize_money("восемьсот")
    assert notes == []
    _, notes = normalize_money("восемьсот", about_money=True)
    assert [v for _, v in notes] == [Decimal(800)]


def test_rub_is_byn() -> None:
    text, _ = normalize_money("отправь в фсзн 100 руб")
    assert "100 BYN" in text

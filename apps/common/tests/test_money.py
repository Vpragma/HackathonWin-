from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from apps.common.clock import MINSK, FixedClock
from apps.common.money import (
    Currency,
    Money,
    format_amount,
    format_date,
    format_datetime,
    format_money,
    normalize_spaces,
    parse_amount,
    q,
    to_decimal,
)


class Sample(BaseModel):
    amount: Money


def test_money_in_json_is_string_with_two_digits():
    assert Sample(amount="1250").model_dump(mode="json") == {"amount": "1250.00"}
    assert Sample.model_validate_json('{"amount": "0.10"}').amount == Decimal("0.10")


def test_money_is_decimal_inside():
    assert isinstance(Sample(amount="3870.40").amount, Decimal)


def test_float_is_rejected():
    with pytest.raises((TypeError, ValidationError)):
        Sample(amount=0.1)
    with pytest.raises(TypeError):
        to_decimal(1250.5)


def test_more_than_two_decimals_is_rejected():
    with pytest.raises(ValidationError):
        Sample(amount="10.001")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0.005", "0.01"), ("0.004", "0.00"), ("1.115", "1.12"), ("2.675", "2.68"), ("-0.005", "-0.01")],
)
def test_rounding_is_half_up_to_cents(value, expected):
    assert q(value) == Decimal(expected)


def test_commission_arithmetic_stays_exact():
    available = Decimal("3870.40")
    assert q(available - Decimal("1250.00") - Decimal("1.20")) == Decimal("2619.20")
    assert Decimal("0.10") + Decimal("0.20") == Decimal("0.30")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1250", "1 250,00"),
        ("3870.4", "3 870,40"),
        ("0.5", "0,50"),
        ("999", "999,00"),
        ("1000000", "1 000 000,00"),
        ("-45", "-45,00"),
    ],
)
def test_format_amount(value, expected):
    assert normalize_spaces(format_amount(value)) == expected


def test_amount_never_breaks_across_lines():
    """Между разрядами и перед валютой — неразрывный пробел, обычных пробелов в сумме нет."""
    text = format_money("1250000.5")
    assert text == "1\u00a0250\u00a0000,50\u00a0BYN"
    assert " " not in text
    assert parse_amount(format_amount("1250000.5")) == Decimal("1250000.50")


def test_format_money_and_dates():
    assert normalize_spaces(format_money("1250")) == "1 250,00 BYN"
    assert normalize_spaces(format_money(Decimal("500"), Currency.USD)) == "500,00 USD"
    assert format_date(date(2026, 11, 20)) == "20.11.2026"
    assert format_datetime(datetime(2026, 11, 20, 14, 5, tzinfo=MINSK)) == "20.11.2026 14:05"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("800", "800.00"), ("1 250,00", "1250.00"), ("1250.5", "1250.50"), (" 45 ", "45.00")],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "12,345", "1.2.3", "10 руб"])
def test_parse_amount_rejects_garbage(text):
    assert parse_amount(text) is None


def test_fixed_clock_moves_only_on_command():
    clock = FixedClock("2026-11-28T12:00:00+03:00")
    assert clock.today() == date(2026, 11, 28)
    assert clock.now().utcoffset().total_seconds() == 3 * 3600
    clock.advance(minutes=6)
    assert clock.now().minute == 6


@pytest.mark.parametrize("bad", [800.5, 0.1, True, None, [800], {"amount": 1}])
def test_wrong_type_in_model_is_validation_error_not_crash(bad):
    """Ошибка BUG-005: сумма числом с точкой в JSON — это отказ проверки (422), а не падение сервиса (500)."""
    with pytest.raises(ValidationError):
        Sample(amount=bad)
    with pytest.raises(ValidationError):
        Sample.model_validate({"amount": bad})


@pytest.mark.parametrize("bad", ["1e3", "1E+3", "NaN", "Infinity", "-inf", "0x10", "1_000", "١٢٣", "12.", ".5", ""])
def test_only_plain_decimal_notation_is_money(bad):
    """Ошибка BUG-004: «1e3» не превращается в 1 000,00."""
    with pytest.raises(ValidationError):
        Sample(amount=bad)
    with pytest.raises(ValueError):
        to_decimal(bad)


def test_plain_notation_still_works():
    assert Sample(amount="800").amount == Decimal("800.00")
    assert Sample(amount="1 250,5").amount == Decimal("1250.50")
    assert Sample(amount="1\u00a0250,00").amount == Decimal("1250.00")
    assert Sample(amount=800).amount == Decimal("800.00")
    assert Sample(amount=Decimal("0.01")).amount == Decimal("0.01")

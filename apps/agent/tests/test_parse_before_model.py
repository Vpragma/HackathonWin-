"""Пункт 8.3 (docs/13, раздел 4, п. 3): суммы, даты, валюты, получатели и ссылки на сказанное разбирает код до
модели. Сводный тест по разборщикам; подробные — в test_money_words.py, test_payee_match.py, test_dialog_state.py,
apps/agent/tools/tests/test_periods_year.py, test_intent_registry.py."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from apps.agent.core import intent
from apps.agent.core.money_words import find_amounts
from apps.agent.tools.payee_match import is_contraction, role_alias
from apps.agent.tools.periods import ambiguous_phrase, resolve_period
from apps.agent.tools.wave2.reminder import parse_when

TODAY = date(2026, 11, 25)  # среда


@pytest.mark.parametrize(
    ("said", "amount"),
    [("заплати 1 250,50 ковалёву", "1250.50"), ("переведи 800 за аренду", "800"), ("отправь 100 руб", "100")],
)
def test_amounts_in_digits(said: str, amount: str) -> None:
    assert intent.user_amounts(said) == [Decimal(amount)]


@pytest.mark.parametrize(("said", "value"), [("пятихатку отправь", "500"), ("переведи тыщу", "1000")])
def test_amounts_in_words(said: str, value: str) -> None:
    assert [f.value for f in find_amounts(said)] == [Decimal(value)]


def test_periods_and_days_are_dates_from_code() -> None:
    p = resolve_period("за прошлый месяц", TODAY)
    assert (p.date_from, p.date_to) == (date(2026, 10, 1), date(2026, 10, 31))
    assert ambiguous_phrase("в последнем месяце") is not None  # двусмысленно — код спросит с точными датами
    assert parse_when("в пятницу", TODAY) == date(2026, 11, 27)


def test_payees_by_contraction_and_role() -> None:
    assert is_contraction("бухпрофи", "ООО «Бухгалтер-Профи»")
    assert role_alias("заплати бухгалтерам 250") is not None


def test_reference_to_said_and_polite_turns() -> None:
    assert intent.social_kind("всё, пока") == "bye"
    assert intent.social_kind("спасибо, а сколько у меня денег?") is None  # дело важнее вежливости
    assert "cancel_document" in intent.allowed_drafts("удали все мои черновики")

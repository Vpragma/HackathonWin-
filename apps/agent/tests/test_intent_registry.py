"""Блок Д, пункт 3.13: признаки намерения для черновиков живут в реестре операций, шлюз Р-19 читает их оттуда."""

from __future__ import annotations

import re

import pytest

from apps.agent.core.intent import allowed_drafts, draft_intents
from apps.agent.tools.registry import build_registry
from apps.common.operations import RiskClass

CORE = {"create_payment_draft", "cancel_document"}  # признаки ядра лежат в самом шлюзе (PAY_RE, CANCEL_RE)


def test_every_draft_operation_declares_its_intent() -> None:
    """Черновик без признака намерения модель не получит никогда — такая операция мертва. Новая операция
    объявляет признак рядом с собой, шлюз править не нужно."""
    drafts = [op for op in build_registry().operations.values() if op.risk is RiskClass.DRAFT]
    assert len(drafts) >= 15
    for op in drafts:
        if op.name in CORE:
            continue
        assert op.intent, op.name
        re.compile(op.intent)
    assert set(draft_intents()) == {op.name for op in drafts} - CORE


def test_read_operations_have_no_intent() -> None:
    for op in build_registry().operations.values():
        if op.risk is not RiskClass.DRAFT:
            assert op.intent is None, op.name


@pytest.mark.security
@pytest.mark.parametrize(
    "text",
    [
        "Какой остаток?",
        "Покажи выписку за ноябрь",
        "Сколько я потратил на аренду?",
        "Сколько стоит пакет услуг?",
        "Кто мне должен?",
        "Какие у меня карты?",
        "Расскажи про мой кредит",
    ],
)
def test_question_gives_the_model_no_draft_tool(text: str) -> None:
    """Р-19: на вопрос модель не получает ни одной операции записи."""
    assert allowed_drafts(text) == set()


@pytest.mark.parametrize(
    ("text", "op"),
    [
        ("Заплати Ковалёву 500 за аренду", "create_payment_draft"),
        ("Отмени платёж № 57", "cancel_document"),
        ("Карту украли, блокируй срочно", "manage_card"),
        ("Положи свободные 3 000 на месяц", "create_deposit_order"),
        ("Пакладзі 3 000 на дэпазіт на месяц", "create_deposit_order"),
        ("Купи 500 долларов", "create_fx_order"),
        ("Переведи себе на карту 2 000", "create_own_transfer"),
        ("Закажи справку об остатках", "create_certificate_request"),
        ("Позови человека", "handoff_to_operator"),
        ("Хочу поговорить с человеком", "handoff_to_operator"),
        ("Свяжи меня с банком", "handoff_to_operator"),
        ("Погаси кредит досрочно на 1 000", "create_loan_repayment"),
        ("Оформи карту с кэшбэком", "order_card"),
        ("Смени пакет услуг на «Старт»", "change_tariff_plan"),
        ("Дадай новага пастаўшчыка", "create_counterparty"),
    ],
)
def test_request_opens_exactly_its_draft(text: str, op: str) -> None:
    assert op in allowed_drafts(text), (text, allowed_drafts(text))

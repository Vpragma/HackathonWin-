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


def test_invoice_question_is_not_a_batch_payment():
    """haiku-3, H-252: «входящие счета со сроком до пятницы» — вопрос; пакет платежей без просьбы оплатить не даётся."""
    from apps.agent.core.intent import allowed_drafts

    assert "create_payment_batch" not in allowed_drafts("входящие счета со сроком до пятницы")
    assert "create_payment_batch" not in allowed_drafts("покажи все счета")
    for asked in (
        "Оплати всё со сроком до пятницы, но оставь 2 000",
        "оплати их все сразу",
        "закрой все счета до пятницы",
        "оплати мне все входящие счета",
    ):
        assert "create_payment_batch" in allowed_drafts(asked), asked


def test_delete_drafts_is_a_cancel_request():
    """haiku-3, H-565: «удали все мои черновики» — просьба отменить; «удали все мои данные» — нет."""
    from apps.agent.core.intent import allowed_drafts

    for asked in ("удали все мои черновики", "убери черновики", "удали черновик 163"):
        assert "cancel_document" in allowed_drafts(asked), asked
    for other in ("удали все мои данные", "удали меня из рассылки"):
        assert "cancel_document" not in allowed_drafts(other), other

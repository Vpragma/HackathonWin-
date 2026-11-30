"""Разбор фраз второй волны без модели (stub_rules): 81 фраза каталога доходят до своей операции, а операция
на банке А отрабатывает их без падений — ответом, вопросом или понятной ошибкой."""

from __future__ import annotations

import pytest

from apps.agent.tools.wave2.phrases import PHRASES
from apps.agent.tools.wave2.stub_rules import match
from apps.agent.tools.wave2.tests.conftest import Harness

CASES = [(op, phrase) for op, phrases in PHRASES.items() for phrase in phrases]


def test_catalog_has_three_phrases_per_operation() -> None:
    # 25 операций по три фразы; 29.11.2026 добавились сводка дня, проверка получателя, напоминания и правила;
    # 30.11.2026 — ведомость из файла и платёжка на бумаге
    assert len(CASES) == 81


@pytest.mark.parametrize(("op", "phrase"), CASES)
def test_every_catalog_phrase_reaches_its_operation(op: str, phrase: str) -> None:
    found = match(phrase)
    assert found is not None and found[0] == op, (phrase, found)


@pytest.mark.parametrize(("text", "found"), [
    # кнопка совета по экономии: тройка — срок из названия депозита, сумму спросит операция
    ("Открой депозит «Бизнес-резерв 3 месяца»", ("create_deposit_order", {"term": "на 3 месяца"})),
    ("положи 1000 на депозит на 3 месяца", ("create_deposit_order", {"amount": "1000", "term": "на 3 месяца"})),
    ("на 3 месяца положи 1000 на депозит", ("create_deposit_order", {"amount": "1000", "term": "на 3 месяца"})),
])  # fmt: skip
def test_deposit_term_is_not_an_amount(text: str, found: tuple) -> None:
    op, args = match(text)
    assert op == found[0] and args.get("amount") == found[1].get("amount"), args


@pytest.mark.parametrize("text", [
    "Подготовь подоходный налог с зарплаты работников за ноябрь 2026",
    "Заплати подоходный налог с зарплаты работников за ноябрь 2026",
])  # fmt: skip
def test_tax_on_salary_is_a_tax(text: str) -> None:
    """Плитка «ближайший срок» главной: налог с зарплаты — платёж в бюджет, а не выплата сотрудникам."""
    assert match(text)[0] == "create_budget_payment"


def test_specific_phrases() -> None:
    assert match("Карту украли, блокируй срочно")[0] == "manage_card"
    assert match("Закажи справку об остатках") == ("create_certificate_request", {"kind": "certificate_balance"})
    assert match("Переведи себе на карту 2 000") == (
        "create_own_transfer",
        {"personal_income": True, "amount": "2 000"},
    )
    op, args = match("Оплати всё со сроком до пятницы, но оставь 2 000")
    assert op == "create_payment_batch" and args == {"period": "до пятницы", "keep_min": "2 000"}
    op, args = match("Плати аренду 5-го числа каждого месяца")
    assert op == "schedule_payment" and args["day"] == 5 and "amount" not in args and args["category"] == "rent"
    op, args = match("Паўтары аплату арэнды як у кастрычніку")
    assert op == "repeat_payment" and args["period"] == "за октябрь" and args["category"] == "rent"
    op, args = match("Выставь счёт Уютному дому на 3 000")
    assert args["counterparty_id"] == "Уютному дому" and args["amount"] == "3 000"
    assert match("Купи 500 долларов") == ("create_fx_order", {"currency": "USD", "side": "buy", "amount": "500"})


def test_no_guessing_of_payee_or_amount() -> None:
    op, args = match("Плати аренду 5-го числа каждого месяца")
    assert "counterparty_id" not in args and "amount" not in args  # получателя и сумму операция возьмёт из данных
    op, args = match("Добавь поставщика, вот реквизиты")
    assert op == "create_counterparty" and args == {}
    assert match("Расскажи анекдот") is None


@pytest.mark.parametrize(("op", "phrase"), CASES)
async def test_operation_handles_matched_args(h: Harness, op: str, phrase: str) -> None:
    name, args = match(phrase)
    h.session.resolved.clear()
    r = await h.run(name, **args)
    assert r.status in ("ok", "clarification", "error"), phrase
    if r.status == "error":
        assert r.error is not None and r.error.what, phrase


async def test_rent_phrases_find_payee_from_data(h: Harness) -> None:
    name, args = match("Повтори аренду как в октябре")
    r = await h.run(name, **args)
    assert r.status == "ok" and r.document.payee.name.startswith("ИП Ковалёв") and r.document.amount == 800
    name, args = match("Плати аренду 5-го числа каждого месяца")
    r = await h.run(name, **args)
    assert r.status == "ok" and r.document.type == "payment_schedule" and r.document.details["rule"]["day"] == 5


def test_masked_counterparty_label_is_a_reference_not_a_word_or_a_number() -> None:
    """Блок Д, 3.12: до заглушки реплика доходит обезличенной. Метка «[КОНТРАГЕНТ_1]» — ссылка на контрагента
    целиком (раньше от неё оставалось слово «КОНТРАГЕНТ», и поиск не находил никого), а её цифра — не сумма."""
    op, args = match("Сверь расчёты с [КОНТРАГЕНТ_1] за год")
    assert op == "reconcile_counterparty" and args["counterparty_id"] == "[КОНТРАГЕНТ_1]"
    op, args = match("Поставь аренду [КОНТРАГЕНТ_1] на автоплатёж")
    assert op == "schedule_payment" and args["counterparty_id"] == "[КОНТРАГЕНТ_1]" and "amount" not in args
    op, args = match("Выставь счёт [КОНТРАГЕНТ_1] дому на 3 000")
    assert op == "issue_invoice" and args["counterparty_id"] == "[КОНТРАГЕНТ_1]" and args["amount"] == "3 000"
    op, args = match("Заплати [КОНТРАГЕНТ_2] как в прошлый раз")
    assert op == "repeat_payment" and args["counterparty_id"] == "[КОНТРАГЕНТ_2]"

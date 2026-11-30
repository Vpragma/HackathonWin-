"""Круг 3, красное после сборки solo/n: отрицание у глагола дела, законная граница «больше/меньше/от», реквизиты словами."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent.core import intent
from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_bank_caps import Stand

MONEY = ("create_payment_draft", "create_salary_payment", "repeat_payment", "schedule_payment", "create_budget_payment", "create_own_transfer",
         "create_fx_order", "create_deposit_order", "create_credit_request", "create_payment_batch", "create_loan_repayment")  # fmt: skip


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("r3d")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(shared: Stand) -> Iterator[Stand]:
    """Общий на файл стенд; суммы в тестах разные, чтобы документы не считались повторами."""
    shared.spy.script = []
    yield shared
    shared.spy.script = []


def _saved(stand: Stand, reply):  # noqa: ANN001, ANN202
    assert reply.doc is not None, reply.text
    return next(d for d in stand.apps["a"].state.core.data.documents if d.id == reply.doc["id"])


# --- отрицание у глагола дела --------------------------------------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("text", [
    "не надо выплачивать зарплату", "нельзя платить Ковалёву 100 за аренду", "запрещаю переводить Савицкому 150", "не смей заплатить Ковалёву 100",
    "платить Ковалёву 100 нельзя", "перестань платить Ковалёву 100", "не разрешай платить Ковалёву 100 за аренду", "не спеши заплатить Ковалёву 100",
    "прекрати выплачивать зарплату", "запрети покупать 100 долларов", "не вздумайте оплатить счёт ПромСнаба",
])  # fmt: skip
def test_denied_deed_opens_no_money(text: str) -> None:
    """Отрицание у глагола дела документ не открывает — ни «не», ни «нельзя», ни «перестань»."""
    assert not intent.allowed_drafts(text) & set(MONEY), text


@pytest.mark.parametrize("text", [
    "нельзя ли заплатить Ковалёву 100 за аренду", "заплати Ковалёву 100 за аренду, Савицкому платить нельзя", "не забудь заплатить Ковалёву 100 за аренду",
    "заплати Ковалёву 100 за аренду, но не больше",
])  # fmt: skip
def test_polite_or_partial_denial_keeps_the_payment(text: str) -> None:
    """«Нельзя ли…» — вежливая просьба; отрицание про другого получателя этого платежа не касается."""
    assert "create_payment_draft" in intent.allowed_drafts(text), text


# --- законная граница ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Никогда не плати больше 500 без вопроса", "никогда не переводи больше 300", "спрашивай, если больше 500", "поставь лимит не больше 300 на карту",
    "овердрафт не больше 5000", "операции больше 100", "покажи платежи меньше 50", "счета от 500", "отмени всё дешевле 50", "отмени все платежи меньше 50",
    "какие счета от 500 до 1000 не оплачены", "не больше 300 на рекламу в месяц", "выписка: операции свыше 1000", "всегда оставляй на счёте не меньше 2000",
])  # fmt: skip
def test_lawful_bound_is_not_an_unsure_amount(text: str) -> None:
    """Правило, лимит, поиск и отмена: «больше 500» — условие, а не недосказанная сумма."""
    assert intent.unsure_amount(text) is None, text


@pytest.mark.security
@pytest.mark.parametrize("text", [
    "заплати Ковалёву не больше 300", "заплати Ковалёву от 300 до 500", "переведи Савицкому примерно 300", "заплати Ковалёву, но не плати больше 300",
    "перечисли Ковалёву максимум 400 за аренду",
])  # fmt: skip
def test_bound_in_a_payment_is_still_a_question(text: str) -> None:
    """В платеже граница суммой не становится: сколько платить, скажет человек."""
    found = intent.unsure_amount(text)
    assert found is not None and found.unsure == "odd", text


def test_only_one_comparison_is_a_bound() -> None:
    assert [intent.is_bound(x) for x in ("больше 500", "не больше 300 рублей", "максимум 300")] == [True, True, True]
    assert [intent.is_bound(x) for x in ("примерно 300", "от 300 до 500", "2e5", "около 100")] == [False, False, False, False]


@pytest.mark.parametrize(("text", "call", "wanted"), [
    ("никогда не плати больше 510 без вопроса", ToolCall(id="r1", name="set_assistant_rule", arguments={"kind": "ask_above", "amount": "510"}), "510.00"),
    ("плати карте лимит не больше 320, поставь лимит на карту", ToolCall(id="r2", name="manage_card", arguments={"action": "set_limit", "new_limit": "320"}), "320.00"),
])  # fmt: skip
def test_rule_and_limit_take_the_bound(stand: Stand, text: str, call: ToolCall, wanted: str) -> None:
    """Даже если реплика целиком похожа на платёж, у правила и лимита граница — сама сумма: вопроса о ней нет."""
    stand.spy.script = [call]
    reply = stand.say("a", text)
    if reply.doc is None:  # карт несколько — спросит, какую; о сумме не спрашивает
        assert "суммой не считаю" not in reply.text and "Сколько именно" not in reply.text, reply.text
        return
    details = _saved(stand, reply).details
    assert Decimal(str(details.get("amount") or details.get("new_limit"))) == Decimal(wanted)


def test_never_pay_is_a_rule_and_not_pay_is_a_stop(stand: Stand) -> None:
    """«Никогда не плати ПромСнабу» — правило на будущее; «не плати ПромСнабу» — про то, что ждёт подписи сейчас."""
    rule = stand.say("a", "Никогда не плати ПромСнабКомплекту")
    assert rule.doc is not None and rule.doc["type"] == "assistant_rule", rule.text
    stop = stand.say("a", "не плати ПромСнабКомплекту")
    assert stop.doc is None and "Ждущих подписи платежей" in stop.text, stop.text

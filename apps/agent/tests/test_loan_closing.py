"""«Сколько, если закрыть кредит сейчас», «а че так много», «сколько рублей надо на 100 евро» — расчёт кодом
(круг проверяющих 3: А18, А19)."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from apps.agent.core.hypo import LOAN_RE, NEED_RE, WHY_MUCH_RE
from apps.agent.gateway.journaled import JournaledGateway
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools.money.reads import asks_closing

D = Decimal
MONEY_RE = re.compile(r"(\d[\d ]*,\d\d) BYN")


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("closing")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


def said(body: dict) -> str:
    raw = [body["summary"], *(body.get("view") or {}).get("more_text", [])]
    return " ".join(raw).replace("\u00a0", " ")


def amounts(text: str) -> list[Decimal]:
    return [D(x.replace(" ", "").replace(",", ".")) for x in MONEY_RE.findall(text)]


@pytest.mark.parametrize("text", [
    "скока выйдет если закрыть кредит прям сейчас", "сколько нужно, чтобы погасить кредит полностью сегодня",
    "сколько надо заплатить, чтобы закрыть кредит", "какая сумма досрочного погашения кредита сегодня",
])  # fmt: skip
def test_closing_sum_is_the_bank_quote_not_the_next_payment(shared: Stand, text: str) -> None:
    """А18: отвечал ближайшим платежом 587,56 — его можно принять за сумму закрытия."""
    reply = shared.say("a", text)
    first = reply.body["summary"].replace("\u00a0", " ").splitlines()[0]
    total, principal, interest = amounts(first)
    assert first.startswith("Закрыть кредит сегодня, ") and "основной долг" in first and "проценты по сегодня" in first
    assert total == principal + interest and principal == D("4430.48"), first
    assert reply.doc is None and not reply.body["pending_actions"], "вопрос о сумме документа не создаёт"
    whole = said(reply.body)
    assert "587,56 BYN" not in first and "Это не ближайший платёж" in whole, whole


def test_why_so_much_is_the_composition(stand: Stand) -> None:
    first = stand.say("a", "скока выйдет если закрыть кредит прям сейчас")
    why = stand.say("a", "а че так много", session=first.body["session_id"])
    text = said(why.body)
    total, principal, interest = amounts(first.body["summary"].replace("\u00a0", " ").splitlines()[0])
    assert why.kind == "answer" and text.startswith("Закрыть кредит — вернуть сразу весь остаток"), text
    assert {total, principal, interest} <= set(amounts(text)) and "% годовых" in text, text
    assert "других сумм в ней нет" in text and "Зато не заплатите" in text, text


def test_why_so_much_after_the_next_payment_is_about_it(stand: Stand) -> None:
    first = stand.say("a", "когда платёж по кредиту")
    assert "587,56 BYN" in said(first.body)
    why = said(stand.say("a", "почему так много?", session=first.body["session_id"]).body)
    parts = amounts(why)
    assert why.startswith("Платёж ") and parts[0] == D("587.56") == parts[1] + parts[2], why


def test_prepare_after_the_calculation_is_the_full_repayment(stand: Stand) -> None:
    first = stand.say("a", "скока выйдет если закрыть кредит прям сейчас")
    total = amounts(first.body["summary"].replace("\u00a0", " "))[0]
    doc = stand.say("a", "подготовь", session=first.body["session_id"]).doc
    assert doc is not None and doc["type"] == "loan_repayment" and D(str(doc["amount"])) == total


def test_bank_that_does_not_name_the_interest(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """Банк не назвал процентов по сегодня — сказано, чего нет; число из воздуха не берётся."""

    real = JournaledGateway.optional

    async def silent(self: JournaledGateway, name: str, *args: Any, default: Any = None, **kwargs: Any) -> Any:
        if name == "quote_full_repayment":
            return default, None, False
        return await real(self, name, *args, default=default, **kwargs)

    monkeypatch.setattr(JournaledGateway, "optional", silent)
    reply = stand.say("a", "скока выйдет если закрыть кредит прям сейчас")
    text = said(reply.body)
    assert reply.kind == "answer" and "Сумму этих процентов банк не сообщил" in text and amounts(text) == [D("4430.48")], text


def test_bank_without_loans_says_so(shared: Stand) -> None:
    reply = shared.say("b", "скока выйдет если закрыть кредит прям сейчас")
    assert reply.kind == "answer" and "кредит" in reply.text.lower(), reply.text
    assert "587" not in reply.text


@pytest.mark.parametrize(("text", "hit"), [
    ("скока выйдет если закрыть кредит прям сейчас", True), ("сколько стоит закрыть кредит", True),
    ("какой суммой погасить кредит", True), ("сколько осталось до закрытия кредита", False),
    ("сколько сэкономлю, если погасить досрочно", False), ("сколько будет, если внести 1000 досрочно", False),
    ("когда закрою кредит", False), ("погаси кредит полностью", False), ("сколько платить по кредиту в месяц", False),
])  # fmt: skip
def test_closing_words(text: str, hit: bool) -> None:
    assert asks_closing(text) is hit


@pytest.mark.parametrize(("text", "hit"), [
    ("а че так много", True), ("почему так много?", True), ("а чего столько", True), ("откуда такая сумма", True),
    ("ого, а почему так дорого", True), ("что с налогами", False), ("почему не прошёл платёж", False),
    ("что так долго", False), ("сколько стоит обслуживание", False),
])  # fmt: skip
def test_why_so_much_words(text: str, hit: bool) -> None:
    assert bool(WHY_MUCH_RE.search(text)) is hit


# --- А19: валюта ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "words"), [
    ("скока рублей надо чтоб купить 100 евро", ["100,00 EUR × 3,49 = 349,00 BYN", "Счёта в EUR у вас нет"]),
    ("сколько рублей нужно на 100 евро", ["349,00 BYN"]),
    ("во сколько мне обойдутся 100 долларов", ["100,00 USD", "301,00 BYN"]),
])  # fmt: skip
def test_rubles_for_the_currency_without_an_account(shared: Stand, text: str, words: list[str]) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    text_ = reply.body["summary"].replace("\u00a0", " ")
    assert reply.kind == "answer" and all(w in text_ for w in words), text_
    assert shared.documents("a") == before


def test_order_without_an_account_gives_the_sum_and_the_rates_button(stand: Stand) -> None:
    """Кнопка под отказом — про дело: «Курсы банка», а не список получателей."""
    reply = stand.say("a", "купи 100 евро")
    error = reply.body["error"]
    assert error is not None and "Счёта в EUR у вас нет" in error["what"]
    assert "349,00" in error["next_text"], error
    labels = [o["label"] for o in error["next"]]
    assert labels[0] == "Курсы банка" and "Показать список" not in labels, labels
    pressed = stand.say("a", "Курсы банка", session=reply.body["session_id"], option="fx_rates")
    assert pressed.kind == "answer" and "EUR" in pressed.text and "контрагент" not in pressed.text.lower(), pressed.text


@pytest.mark.parametrize(("text", "hit"), [
    ("скока рублей надо чтоб купить 100 евро", True), ("сколько нужно на 200 долларов", True),
    ("во сколько обойдутся 50 евро", True), ("какой курс евро", False), ("купи 100 евро", False),
])  # fmt: skip
def test_need_words(text: str, hit: bool) -> None:
    assert bool(NEED_RE.search(text)) is hit


def test_loan_word() -> None:
    assert LOAN_RE.search("закрыть кредит") and not LOAN_RE.search("закрыть счёт")

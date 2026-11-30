"""«А если …»: расчёт чтением, без документа; «подготовь» следом — документ по этому расчёту (проверяющий, п. 36, 40, 42)."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent.core.hypo import DO_IT_RE
from apps.agent.core.references import spoken
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools.wave2.whatif import annuity, months_of

D = Decimal


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("hypo")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize(("bank", "text", "words"), [
    ("a", "а если все мои баксы продать скока выйдет", ["1 250,00 USD × 2,96 = 3 700,00 BYN"]),
    ("a", "сколько выйдет, если купить 100 долларов", ["100,00 USD", "301,00 BYN"]),
    ("a", "сколько дадут на депозит если положу 1000 на 3 месяца", ["9,5 %", "23,42", "1 023,42"]),
    ("a", "сколько платить в месяц, если взять 5000", ["24 мес", "16 %", "244,82", "назовёт банк"]),
    ("a", "сколько спишется, если заплатить Ковалёву 500", ["500,00 BYN + комиссия 0,00 BYN = спишется 500,00 BYN"]),
    ("a", "сколько спишется, если перевести стеклодекору 500", ["комиссия 1,20", "501,20"]),
    ("b", "сколько спишется, если заплатить Доброму хвосту 500", ["500,00 BYN", "спишется"]),
])  # fmt: skip
def test_answer_is_a_calculation(shared: Stand, bank: str, text: str, words: list[str]) -> None:
    before = shared.documents(bank)
    reply = shared.say(bank, text)
    assert reply.kind == "answer" and all(w in reply.text for w in words), reply.text
    assert shared.documents(bank) == before and not reply.body["pending_actions"]


@pytest.mark.parametrize(("first", "second", "kind", "amount"), [
    ("сколько выйдет, если продать 200 долларов", "подготовь заявку", "fx_order", "200"),
    ("сколько дадут на депозит если положу 1000 на 3 месяца", "давай, оформи", "deposit_order", "1000"),
    ("сколько спишется, если заплатить Ковалёву 500", "да, подготовь платёж", "payment_order", "500"),
])  # fmt: skip
def test_do_it_after_the_calculation(stand: Stand, first: str, second: str, kind: str, amount: str) -> None:
    asked = stand.say("a", first)
    assert asked.doc is None
    done = stand.say("a", second, session=asked.body["session_id"])
    if kind == "payment_order":  # за что платёж, человек ещё не сказал: сначала вопрос, назначение не придумывается
        assert done.kind == "clarification" and done.doc is None, done.text
        done = stand.say("a", "за аренду за ноябрь", session=asked.body["session_id"])
    assert done.doc is not None and done.doc["type"] == kind and D(str(done.doc["amount"])) == D(amount)


@pytest.mark.parametrize(("text", "hit"), [
    ("подготовь", True), ("да, подготовь платёж", True), ("давай, оформи", True), ("подай заявку", True),
    ("подготовь платёж Ковалёву 300", False), ("а если 200?", False), ("не надо", False),
])  # fmt: skip
def test_do_it_words(text: str, hit: bool) -> None:
    assert bool(DO_IT_RE.match(spoken(text).strip())) is hit


@pytest.mark.parametrize(("amount", "rate", "months", "pay"), [
    ("5000", "16", 24, "244.82"), ("1200", "0", 12, "100.00"), ("10000", "14.5", 12, "900.23"),
])  # fmt: skip
def test_monthly_payment(amount: str, rate: str, months: int, pay: str) -> None:
    assert annuity(D(amount), D(rate), months) == D(pay)


@pytest.mark.parametrize(("text", "months"), [("на 2 года", 24), ("на 18 месяцев", 18), ("на год", 12), ("на полгода", 6), ("взять 5000", None)])
def test_months_by_words(text: str, months: int | None) -> None:
    assert months_of(text) == months


def test_loan_counts_the_same_as_the_forecast(shared: Stand) -> None:
    """«Денег хватает» по кредиту и прогноз на тот же день — одни и те же числа: неоплаченные счета не забыты."""
    loan = shared.say("a", "хватит ли денег на платёж по кредиту")
    line = next(x for x in [*loan.text.splitlines(), *loan.body["view"].get("more_text", [])] if "на счёте сейчас" in x)
    assert "на счета, обязательные платежи и документы на подписи уйдёт" in line  # ждущее подписи тоже посчитано
    left = shared.say("a", "что у меня с кредитом, сколько осталось")
    assert left.text.startswith("Осталось выплатить")

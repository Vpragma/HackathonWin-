"""Круг 3, проверяющий Б (настоящая модель): вопрос о платеже — не платёж, буква в числе, назначение без обрывков. Рядом — обратные
примеры: то, что было просьбой, ею и осталось."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent import texts
from apps.agent.core import intent, purposes
from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_bank_caps import Stand


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("r3b")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


# --- Н6: спросил, хватит ли, — выписал платёж -------------------------------------------------------------------------------------
QUESTIONS = [
    ("а если я заплачу ковалёву 100 за аренду, хватит?", "enough"), ("а если я заплачу бондарю 100 за солярку, хватит?", "enough"), ("стоит ли платить ковалёву 200?", "worth"),
    ("я уже заплатил ковалёву 300?", "paid"), ("хватит ли денег заплатить ковалёву 100?", "enough"), ("если заплачу ковалёву 100, хватит денег?", "enough"), ("нужно ли платить ковалёву 100?", "worth"),
    ("заплачу ковалёву 100, хватит?", "enough"), ("я заплатил ковалёву 300?", "paid"), ("заплатил ли я ковалёву 300", "paid"), ("хватит ли мне, чтобы заплатить ковалёву 100 за аренду", "enough"),
    ("кали заплачу ковалёву 100, хопіць?", "enough"), ("ці варта плаціць ковалёву 200?", "worth"),
]


@pytest.mark.parametrize(("text", "kind"), QUESTIONS)
def test_question_about_a_payment_opens_nothing(text: str, kind: str) -> None:
    assert intent.about_payment(text) == kind
    assert not intent.allowed_drafts(text) & {"create_payment_draft", "repeat_payment", "schedule_payment", "create_payment_batch"}


@pytest.mark.parametrize(("text", "kind"), QUESTIONS)
@pytest.mark.parametrize("bank", ["a", "b"])
def test_question_about_a_payment_prepares_nothing(shared: Stand, bank: str, text: str, kind: str) -> None:
    before = shared.documents(bank)
    reply = shared.say(bank, text)
    assert reply.doc is None and shared.documents(bank) == before, reply.text
    assert reply.text != texts.t("clarify.purpose.question"), reply.text
    if bank == "a" and "ковал" in text and kind != "paid":
        assert "останется" in reply.text and "«подготовь платёж»" in reply.text, reply.text
    if bank == "a" and "ковал" in text and kind == "enough":
        assert reply.text.startswith("Хватит"), reply.text


@pytest.mark.parametrize("text", [
    "заплати ковалёву 100 за аренду, если хватит денег", "хочу перевести ковалёву 300 за аренду", "хватит болтать, переведи ковалёву 100 за аренду", "заплачу ковалёву 100 за аренду",
    "можно ли перевести ковалёву 100 за аренду?", "мне надо ковалёву 100 за аренду", "нужно заплатить ковалёву 101 рубль за аренду",
])  # fmt: skip
def test_request_stays_a_request(text: str) -> None:
    assert intent.about_payment(text) is None
    assert "create_payment_draft" in intent.allowed_drafts(text)


def test_not_enough_is_said_first(shared: Stand) -> None:
    reply = shared.say("a", "а если я заплачу ковалёву 100000 за аренду, хватит?")
    assert reply.text.startswith("Не хватит") and reply.doc is None, reply.text


def test_prepare_remembers_what_for(stand: Stand) -> None:
    """Н3: после расчёта «подготовь платёж» помнит и кому, и сколько, и за что."""
    first = stand.say("a", "а если я заплачу ковалёву 100 за уборку, хватит?")
    second = stand.say("a", "подготовь платёж", session=first.body["session_id"])
    assert second.kind == "confirmation_required", second.text
    assert second.doc["amount"] == "100.00" and "уборку" in str(second.doc), second.doc


def test_already_paid_looks_into_the_statement(stand: Stand) -> None:
    reply = stand.say("a", "я уже заплатил ковалёву 800?")
    assert reply.kind == "answer" and "800,00" in reply.text and reply.doc is None, reply.text


def test_broken_model_cannot_pay_out_of_a_question(stand: Stand) -> None:
    stand.spy.script = [ToolCall(id="m1", name="create_payment_draft", arguments={"counterparty_id": "cp_kovalev", "amount": "200", "purpose": "за доски"})]
    before = stand.documents("a")
    reply = stand.say("a", "как думаешь, стоит ли платить этому поставщику 200?")
    stand.spy.script = []
    assert reply.doc is None and stand.documents("a") == before, reply.text


# --- Н10: буква в числе --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "word", "value"), [
    ("заплати связь-онлайн 1О0 за интернет", "1О0", "100"), ("заплати связь-онлайн 1OO за интернет", "1OO", "100"), ("заплати 5о рублей ковалёву", "5о", "50"),
    ("переведи З00 ковалёву за аренду", "З00", "300"), ("l50 рублей савицкому", "l50", "150"), ("заплати ковалёву 1О0,50 за аренду", "1О0,50", "100.50"),
])  # fmt: skip
def test_letter_in_a_number_is_not_an_amount(text: str, word: str, value: str) -> None:
    unsure = intent.unsure_amount(text)
    assert intent.user_amounts(text) == [] and unsure is not None and unsure.unsure == "letter"
    assert unsure.text == word and list(unsure.choices) == [Decimal(value)]


@pytest.mark.parametrize(("text", "amounts"), [
    ("заплати ковалёву 100 за аренду", ["100"]), ("заплати ковалёву 300р", ["300"]), ("кабинет 3б", []), ("оплати счёт № 1О0", []), ("договор 12-О", []), ("заплати О2 100 рублей", ["100"]),
    ("плати за А4 50 рублей", ["50"]), ("купи 100 евро", ["100"]),
])  # fmt: skip
def test_ordinary_number_is_read_as_before(text: str, amounts: list[str]) -> None:
    assert intent.user_amounts(text) == [Decimal(a) for a in amounts]
    assert intent.unsure_amount(text) is None


@pytest.mark.parametrize(("bank", "text"), [("a", "заплати связь-онлайн 1О0 за интернет"), ("b", "заплати Нить-Связь 1О0 за интернет"), ("a", "положи З00 на депозит на месяц")])
def test_letter_in_a_number_is_asked_with_a_button(stand: Stand, bank: str, text: str) -> None:
    before = stand.documents(bank)
    asked = stand.say(bank, text)
    assert asked.kind == "clarification" and asked.doc is None and stand.documents(bank) == before, asked.text
    labels = [o["label"] for o in asked.body.get("options") or []]
    assert any(",00 BYN" in x.replace(" ", " ") for x in labels), (asked.text, labels)


def test_letter_question_continues_the_payment(stand: Stand) -> None:
    asked = stand.say("a", "заплати связь-онлайн 1О0 за интернет")
    done = stand.say("a", "да, 100", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["amount"] == "100.00", done.text
    assert "интернет" in str(done.doc), done.doc


# --- Н12: один сторож назначения ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("raw", "kept"), [
    ("Оплата за солярку кинь", "Оплата за солярку"), ("белорусских", ""), ("рублей", ""), ("50 белорусских рублей", ""), ("срочно", ""), ("за интернет 18 BYN", "за интернет"),
    ("Оплата за интернет 18 BYN", "Оплата за интернет"), ("не аренда, а за воду", "Оплата за воду"), ("Оплата за не аренду, а воду", "Оплата за воду"), ("за воду, а не за аренду", "за воду"),
    ("Оплата за аренду и не плати", "Оплата за аренду"), ("Оплата за аренду и не плати ковалёву ничего", "Оплата за аренду"), ("кинь за солярку", "за солярку"), ("давай за доставку", "за доставку"),
])  # fmt: skip
def test_guard_of_the_purpose(raw: str, kept: str) -> None:
    assert purposes.guard(raw) == kept


@pytest.mark.parametrize("purpose", [
    "Аренда помещения по договору № 12-А от 10.01.2026 за декабрь 2026. Без НДС", "за услуги связи, договор 18 от 01.02.2026", "Оплата за пиломатериалы и лак", "Оплата по счёту № 64 от 19.11.2026 за доски",
    "за уборку", "Взносы в ФСЗН за работников за ноябрь 2026", "Оплата за давальческое сырьё", "за кинопоказ", "Оплата за платиновую пластину",
])  # fmt: skip
def test_guard_keeps_a_good_purpose(purpose: str) -> None:
    assert purposes.guard(purpose) == purpose


def _purpose(reply) -> str:  # noqa: ANN001
    return str((reply.doc.get("fields") or {}).get("purpose") or reply.doc.get("purpose") or reply.doc.get("details", {}).get("purpose"))


@pytest.mark.parametrize(("text", "kept"), [
    ("ковалёву 40 рублей за солярку кинь", "Оплата за солярку"), ("заплати ковалёву 41 рубль за солярку давай", "Оплата за солярку"), ("заплати ковалёву 42 за интернет 42 BYN", "Оплата за интернет"),
])  # fmt: skip
def test_command_is_not_a_part_of_the_purpose(stand: Stand, text: str, kept: str) -> None:
    reply = stand.say("a", text)
    assert reply.kind == "confirmation_required" and _purpose(reply) == kept, reply.doc


def test_currency_answer_keeps_the_purpose(stand: Stand) -> None:
    """Вопрос «сколько, в BYN?», ответ «50 белорусских»: валюта — не назначение, «за интернет» из первой реплики цело."""
    asked = stand.say("a", "заплати 50 российских рублей связь-онлайн за интернет")
    assert asked.kind == "clarification", asked.text
    done = stand.say("a", "50 белорусских", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["amount"] == "50.00", done.text
    assert "белорусск" not in _purpose(done) and "интернет" in _purpose(done), done.doc


def test_pay_and_do_not_pay_is_asked(stand: Stand) -> None:
    before = stand.documents("a")
    asked = stand.say("a", "заплати ковалёву 31 рубль за аренду и не плати ковалёву ничего")
    assert asked.kind == "clarification" and stand.documents("a") == before and "не платить" in asked.text, asked.text
    done = stand.say("a", "заплатить", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["amount"] == "31.00" and _purpose(done) == "Оплата за аренду", done.doc


def test_purpose_correction_is_guarded(stand: Stand) -> None:
    first = stand.say("a", "заплати ковалёву 43 рубля за аренду")
    second = stand.say("a", "и назначение не аренда, а за воду", session=first.body["session_id"])
    assert second.doc is not None and "воду" in _purpose(second) and "не аренда" not in _purpose(second).lower(), second.doc

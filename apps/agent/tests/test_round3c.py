"""Круг 3, добавка координатора: сторож назначения во всех платежах, комиссия в одной фразе, язык справки, месяц повтора на 01.12.2026."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest

from apps.agent import texts
from apps.agent.core import intent, purposes, wishes
from apps.agent.llm.base import ToolCall
from apps.agent.tests import test_bank_caps
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools import repeats
from apps.agent.tools.wave2.certificate import language_fix
from apps.agent.tools.wave2.repeat import again


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("r3c")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(shared: Stand) -> Iterator[Stand]:
    """Общий на файл стенд; суммы в тестах разные, чтобы документы не считались повторами."""
    shared.spy.script = []
    yield shared
    shared.spy.script = []


@pytest.fixture(scope="module")
def december(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    """Тот же стенд на сегодняшней дате — 01.12.2026."""
    was, test_bank_caps.NOW = test_bank_caps.NOW, "2026-12-01T10:00:00+03:00"
    try:
        s = Stand(str(tmp_path_factory.mktemp("r3c-dec")))
    finally:
        test_bank_caps.NOW = was
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


def _saved(stand: Stand, reply):  # noqa: ANN001, ANN202
    """Документ, как его хранит банк: у заявок назначения в ответе API нет."""
    assert reply.doc is not None, reply.text
    return next(d for d in stand.apps["a"].state.core.data.documents if d.id == reply.doc["id"])


def _purpose(stand: Stand, reply) -> str:  # noqa: ANN001
    return str(_saved(stand, reply).purpose or "")


def _description(stand: Stand, reply) -> str:  # noqa: ANN001
    return str(_saved(stand, reply).details.get("description") or "")


# --- (2) один сторож назначения: регулярный платёж, повтор, счёт покупателю -----------------------------------------------------------
@pytest.mark.parametrize(("amount", "raw", "kept"), [(91, "за уборку кинь", "за уборку"), (92, "не аренда, а за воду", "Оплата за воду"), (93, "за связь 93 BYN", "Оплата за связь")])
def test_guard_in_a_regular_payment(stand: Stand, amount: int, raw: str, kept: str) -> None:
    asked = stand.say("a", f"каждый месяц 5 числа плати Ковалёву {amount} рублей")
    assert asked.kind == "clarification", asked.text
    reply = stand.say("a", raw, session=asked.body["session_id"])
    assert reply.kind == "confirmation_required" and _purpose(stand, reply) == kept, (reply.text, reply.doc)


def test_guard_stands_before_the_document_of_a_regular_payment(stand: Stand) -> None:
    """Назначение из вызова модели — через того же сторожа: слов валюты и команды в нём нет, пустое — вопрос."""
    stand.spy.script = [ToolCall(id="m1", name="schedule_payment", arguments={"counterparty_id": "cp_kovalev", "amount": "94", "day": 6, "purpose": "белорусских"})]
    reply = stand.say("a", "хочу, чтобы каждый месяц 6 числа с моего счёта уходило 94 белорусских рубля Ковалёву Сергею")
    assert reply.doc is None and reply.kind == "clarification", reply.text


def test_guard_in_a_repeat(stand: Stand) -> None:
    stand.spy.script = [ToolCall(id="m1", name="repeat_payment", arguments={"counterparty_id": "cp_kovalev", "purpose": "за уборку кинь"})]
    reply = stand.say("a", "повтори платёж Ковалёву, только за уборку кинь")
    assert reply.kind == "confirmation_required" and _purpose(stand, reply) == "за уборку", (reply.text, reply.doc)


@pytest.mark.parametrize(("amount", "raw", "kept"), [(201, "стол и два стула, давай", "стол и два стула"), (202, "не шкаф, а стол", "стол")])
def test_guard_in_an_invoice_to_a_buyer(stand: Stand, amount: int, raw: str, kept: str) -> None:
    asked = stand.say("a", f"выставь счёт Лесной поляне на {amount} рублей")
    assert asked.kind == "clarification", asked.text
    reply = stand.say("a", raw, session=asked.body["session_id"])
    assert reply.kind == "confirmation_required" and kept in _description(stand, reply), (reply.text, reply.doc)
    assert "давай" not in _description(stand, reply) and "шкаф" not in _description(stand, reply), reply.doc


def test_price_stays_in_a_description_and_leaves_a_purpose() -> None:
    assert "100 руб" in purposes.guard("столы 2 шт. по 100 руб.", sums=False)
    assert "100" not in purposes.guard("за столы 100 руб.")


def test_regular_rent_has_no_past_month(stand: Stand) -> None:
    """У ежемесячного платежа «за ноябрь 2026» из прошлого платежа было бы неправдой уже во втором месяце."""
    stand.spy.script = [ToolCall(id="m1", name="schedule_payment", arguments={"category": "rent", "day": 5})]
    reply = stand.say("a", "плати аренду 5-го числа каждый месяц")
    assert reply.kind == "confirmation_required" and "Аренда" in _purpose(stand, reply), (reply.text, reply.doc)
    assert not repeats.period_of(_purpose(stand, reply)), _purpose(stand, reply)


# --- (3) «заплати Ковалёву 100 за аренду, какая комиссия?» ----------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "заплати Ковалёву 100 за аренду, какая комиссия?", "переведи ковалёву 101 за аренду, сколько возьмёте за перевод?", "заплати Ковалёву 102 за аренду какая комиссия",
    "заплаці Кавалёву 103 за арэнду, якая камісія?",
])  # fmt: skip
def test_direct_request_with_a_fee_question_in_one_phrase(stand: Stand, text: str) -> None:
    assert "create_payment_draft" in intent.allowed_drafts(text) and not intent.fee_question(text)
    reply = stand.say("a", text)
    assert reply.kind == "confirmation_required" and reply.doc["type"] == "payment_order", reply.text
    assert "омисси" in reply.text, reply.text  # и на вопрос ответили


@pytest.mark.parametrize("clause", [
    "сколько стоит заплатить ковалеву 100", "какая комиссия если перевести 100 ковалеву", "сколько берете за перевод 100 рублей", "какая комиссия", "сколько возьмете если переведи 100",
])  # fmt: skip
def test_price_question_is_still_a_question(clause: str) -> None:
    assert not wishes.pay_clause(clause)


def test_ordinary_payment_does_not_talk_about_a_zero_fee(stand: Stand) -> None:
    reply = stand.say("a", "заплати Ковалёву 104 за аренду")
    assert reply.kind == "confirmation_required" and "Комиссия банка — " not in reply.text, reply.text


# --- (4) А26: язык справки -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "lang"), [
    ("на русском", "ru"), ("справка на русском", "ru"), ("нужна на русском", "ru"), ("русский", "ru"), ("нет, лучше на русском языке", "ru"), ("по-русски", "ru"), ("давай на русском, пожалуйста", "ru"),
    ("на английском", "en"), ("лучше английский", "en"), ("сколько денег на счёте", None), ("закажи справку об остатке", None), ("переведи на русский текст договора", None), ("", None),
])  # fmt: skip
def test_language_said_after_the_request(text: str, lang: str | None) -> None:
    assert language_fix(text) == lang


def _visa(stand: Stand):  # noqa: ANN202
    stand.spy.script = [ToolCall(id="m1", name="create_certificate_request", arguments={"kind": "certificate_balance", "language": "en"})]
    return stand.say("a", "нужна справка об остатке для визы")


def test_chosen_language_has_a_button(stand: Stand) -> None:
    reply = _visa(stand)
    items = (reply.body.get("view") or {}).get("items") or []
    assert [(i["action_label"], i["action_text"]) for i in items] == [("Русский", "справка на русском")], reply.body.get("view")
    assert reply.kind == "confirmation_required" and "английский, для визы" in reply.text, reply.text


@pytest.mark.parametrize("answer", ["справка на русском", "на русском", "нет, нужна на русском"])
def test_russian_after_the_english_one(stand: Stand, answer: str) -> None:
    """Кнопка и слова — одно и то же: новая заявка на русском, прежняя отменена, «для визы» не потеряно."""
    first = _visa(stand)
    second = stand.say("a", answer, session=first.body["session_id"])
    assert second.kind == "confirmation_required" and second.doc["details"]["language"] == "ru", (second.text, second.doc)
    assert second.doc["details"]["kind"] == "certificate_balance" and second.doc["details"]["comment"] == "для визы", second.doc
    old = next(d for d in stand.apps["a"].state.core.data.documents if d.id == first.doc["id"])
    assert str(old.status) == "CANCELLED" and "русский" in second.text, (old.status, second.text)


def test_language_without_a_certificate_prepares_nothing(stand: Stand) -> None:
    before = stand.documents("a")
    assert stand.say("a", "на русском").doc is None and stand.documents("a") == before


# --- (5) повтор: месяц, до которого ещё далеко, в назначение не попадает ------------------------------------------------------------------
RENT = "Аренда помещения по договору № 12-А от 10.01.2026 за {month}. Без НДС"
PLAIN = "Аренда помещения по договору № 12-А от 10.01.2026. Без НДС"


@pytest.mark.parametrize(("last", "today", "expected", "why"), [
    ("ноябрь 2026", date(2026, 12, 1), RENT.format(month="декабрь 2026"), "purpose_periodic"),
    ("декабрь 2026", date(2026, 12, 1), PLAIN, "purpose_periodic_plain"),  # «за январь 2027» первого декабря — нет
    ("ноябрь 2026", date(2026, 11, 25), RENT.format(month="декабрь 2026"), "purpose_periodic"),
    ("декабрь 2026", date(2026, 12, 28), RENT.format(month="январь 2027"), "purpose_periodic"),
    ("ноябрь 2026", date(2026, 11, 5), PLAIN, "purpose_periodic_plain"),
    ("октябрь 2026", date(2026, 12, 1), RENT.format(month="ноябрь 2026"), "purpose_periodic"),
])  # fmt: skip
def test_month_of_a_repeat(last: str, today: date, expected: str, why: str) -> None:
    assert again(RENT.format(month=last), [], today) == (expected, why)


@pytest.mark.parametrize(("purpose", "today", "early"), [
    (RENT.format(month="декабрь 2026"), date(2026, 12, 1), False), (RENT.format(month="январь 2027"), date(2026, 12, 1), True), (RENT.format(month="декабрь 2026"), date(2026, 11, 25), False),
    (RENT.format(month="январь 2027"), date(2026, 12, 22), False), (RENT.format(month="январь 2027"), date(2026, 12, 21), True), ("Оплата за доски", date(2026, 12, 1), False),
])  # fmt: skip
def test_too_early(purpose: str, today: date, early: bool) -> None:
    assert repeats.too_early(purpose, today) is early


def test_repeat_on_the_first_of_december(december: Stand) -> None:
    reply = december.say("a", "повтори платёж Ковалёву")
    assert reply.kind == "confirmation_required" and "Аренда" in _purpose(december, reply), (reply.text, reply.doc)
    assert repeats.period_of(_purpose(december, reply)) in ("декабрь 2026", "") and "январь" not in _purpose(december, reply), _purpose(december, reply)


def test_usual_sum_on_the_first_of_december(december: Stand) -> None:
    reply = december.say("a", "заплати ковалёву 800")
    assert reply.kind == "confirmation_required" and "январь" not in _purpose(december, reply), (reply.text, reply.doc)


def test_text_about_a_purpose_without_a_month_is_ready() -> None:
    assert "без месяца" in texts.t("assumptions.purpose_periodic_plain", purpose=PLAIN)


# --- сначала деньги, потом «за что?» -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
def test_money_is_checked_before_the_purpose_question(stand: Stand, bank: str) -> None:
    who = {"a": "Ковалёву", "b": "Гурко Павлу"}[bank]
    before = stand.documents(bank)
    reply = stand.say(bank, f"заплати {who} 999999")
    assert reply.kind == "error" and stand.documents(bank) == before, reply.text
    assert reply.text != texts.t("clarify.purpose.question"), reply.text


def test_smaller_sum_button_does_not_invent_a_purpose(stand: Stand) -> None:
    reply = stand.say("a", "заплати Ковалёву 999998")
    payloads = [o.get("payload") or {} for o in reply.body.get("options") or []] + [o.get("payload") or {} for o in (reply.body.get("error") or {}).get("next") or []]
    assert all(p.get("purpose") != texts.t("purpose_templates.own") for p in payloads), payloads


def test_bare_word_is_kept_and_command_is_not() -> None:
    assert purposes.guard("Оплата") == "Оплата" and purposes.guard("Оплата кинь") == "" and purposes.guard("белорусских") == ""

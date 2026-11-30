"""Второй проверяющий с браузером (30.11): назначение без команды, получатель по роли вслух, все счета и «хватит ли», слитная речь."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent.core import answers, payees, purposes
from apps.agent.tests.test_bank_caps import Stand

D = Decimal


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("round2b")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize(("purpose", "clean"), [
    ("заплати ковалёву за аренду", "Оплата за аренду"), ("переведи за доставку шкафа", "Оплата за доставку шкафа"), ("заплати ковалёву", ""),
    ("Оплата за аренду", "Оплата за аренду"), ("Аренда помещения по договору", "Аренда помещения по договору"),
])  # fmt: skip
def test_command_is_never_a_purpose(purpose: str, clean: str) -> None:
    from apps.agent.tests.test_namesakes import _cp

    cp = _cp("k1", "ИП Ковалёв Сергей Михайлович")
    spans = [(m.start, m.end) for m in payees.mentions(purpose, [cp])]
    assert purposes.without_command(purpose, cp.name, spans) == clean


@pytest.mark.parametrize("text", ["transfer 50 rubles to kovalev", "pay kovalev 50"])
def test_english_verb_is_not_a_purpose(text: str) -> None:
    assert "трансфер" not in purposes.from_words([text], "ИП Ковалёв Сергей Михайлович").lower()


@pytest.mark.parametrize(("text", "glued"), [
    ("заплатиковалёву50рублейзааренду", "заплати ковалёву 50 рублей за аренду"), ("переведистеклодекору100рублейзастекло", "переведи стеклодекору 100 рублей за стекло"),
    ("заплати ковалёву 50 рублей за аренду", "заплати ковалёву 50 рублей за аренду"), ("договор12", "договор12"),
])  # fmt: skip
def test_unglue(text: str, glued: str) -> None:
    assert payees.unglue(text) == glued


@pytest.mark.parametrize(("text", "kind"), [("мне грустно, денег нет", "sad"), ("сил больше нет", "sad"), ("500", None), ("за доставку", None), ("денег нет на карте, с депозита", None)])
def test_sad_words_are_not_an_answer(text: str, kind: str | None) -> None:
    assert answers.kind(text, "amount") == kind


def test_payee_by_role_is_said_aloud(shared: Stand) -> None:
    for text, word in (("переведи 33 рубля за аренду", "Аренду вы платите"), ("заплати за интернет 18", "Интернет и связь вы платите")):
        reply = shared.say("a", text)
        assert reply.doc is not None and word in reply.text, reply.text
    assert "вы платите" not in shared.say("a", "заплати ковалёву 34 за аренду").text  # назван прямо — говорить не о чем


def test_all_invoices_and_is_it_enough(shared: Stand) -> None:
    """После разговора о другом получателе «что нужно оплатить на этой неделе» — все счета и «хватит / не хватит»."""
    first = shared.say("a", "заплати связь-онлайн 15 за интернет")
    reply = shared.say("a", "Что нужно оплатить на этой неделе?", session=first.body["session_id"])
    assert "неоплаченные счета: 6" in reply.text and ("Хватит на все" in reply.text or "не хватит" in reply.text), reply.text


def test_sad_in_the_middle_of_a_question_keeps_it(shared: Stand) -> None:
    asked = shared.say("a", "заплати савицкому олегу")
    reply = shared.say("a", "мне грустно, денег нет", session=asked.body["session_id"])
    assert reply.kind == "clarification" and "Сочувствую" in reply.text and "Сколько и за что" in reply.text


def test_last_sum_is_named(shared: Stand) -> None:
    reply = shared.say("a", "500 рублей нет 610 ковалёву за аренду")
    assert reply.doc is not None and D(str(reply.doc["amount"])) == D("610") and any("взял последнюю" in a for a in reply.assumptions)


def test_part_of_the_unp_is_said(shared: Stand) -> None:
    assert "УНП неполный" in shared.say("a", "унп 99300002").text

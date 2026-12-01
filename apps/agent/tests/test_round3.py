"""Круг 3 живых проверяющих (01.12.2026): отказ и приказ в ответе на вопрос, код назначения, получатель прошлой фразы."""

# ruff: noqa: E501  — длинные строки: живые фразы

from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.agent.core import answers
from apps.agent.tests.test_bank_caps import Stand

KNOWN = {"a": ("лаккраске", "ЛакКраска"), "b": ("пчёлке", "Пчёлка")}


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


def plain(text: str) -> str:
    return text.replace(chr(0xA0), " ")


# --- Н2: отказ в ответе на «за что?» ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize(
    "no",
    ["нет стой. я про счёт 64 спрашивал, а не платить", "не плати", "стоп, я просто спросил", "я не просил платить", "платить не надо"],
)
def test_refusal_is_not_a_purpose(stand: Stand, bank: str, no: str) -> None:
    first = stand.say(bank, f"заплати {KNOWN[bank][0]} 101")
    assert first.kind == "clarification", first.text
    before = stand.documents(bank)
    second = stand.say(bank, no, session=first.body["session_id"])
    assert second.kind == "answer" and stand.documents(bank) == before, second.text
    third = stand.say(bank, "сколько денег на счёте", session=first.body["session_id"])
    assert third.kind == "answer" and stand.documents(bank) == before, third.text


@pytest.mark.parametrize(
    "said",
    ["за аренду", "оплата пчёлке за учёт", "предоплата за доски", "за ремонт, а не аренду", "за неоплаченный счёт", "не 49, а 150 за дрель"],
)
def test_purpose_is_not_a_refusal(said: str) -> None:
    assert not answers.denies(said)


# --- Н3: новая просьба вместо ответа ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
def test_new_command_replaces_the_question(stand: Stand, bank: str) -> None:
    dat, name = KNOWN[bank]
    first = stand.say(bank, f"заплати {dat} 101")
    assert first.kind == "clarification", first.text
    second = stand.say(bank, f"заплати {dat} 19 за воду", session=first.body["session_id"])
    assert second.kind == "confirmation_required", second.text
    text = plain(second.text)
    assert "19,00" in text and "101,00" not in text and name in text, text
    assert second.doc is not None
    assert second.doc["fields"]["amount"] == "19.00" and "заплати" not in second.doc["fields"]["purpose"].lower(), second.doc


@pytest.mark.parametrize(("said", "rest"), [("заплати 19 за учёт", "19 за учёт"), ("ну переведи 5", "5"), ("оплата аренды", "оплата аренды"), ("заплати", "заплати")])
def test_command_verb_never_reaches_the_purpose(said: str, rest: str) -> None:
    assert answers.without_command(said) == rest


# --- Н8: код назначения — только из списка банка ---------------------------------------------------------------------------
def test_nonsense_is_not_a_purpose_code(stand: Stand) -> None:
    first = stand.say("b", "заплати нить-связь 20 за интернет")
    assert first.kind == "confirmation_required", first.text
    sid = first.body["session_id"]
    second = stand.say("b", "измени назначение на нитки швейные", session=sid)
    assert second.kind == "clarification" and "код" in second.text.lower(), second.text
    before = stand.documents("b")
    third = stand.say("b", "шмябракадабра", session=sid)
    assert third.kind == "clarification" and "код" in third.text.lower() and stand.documents("b") == before, third.text


# --- Н11: получатель прошлой фразы -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("said", ["заплати 60 рублей", "заплати 20 за нитки", "переведи 45"])
def test_payee_of_the_last_phrase_is_not_taken_silently(stand: Stand, bank: str, said: str) -> None:
    dat, name = KNOWN[bank]
    first = stand.say(bank, f"заплати {dat} 101 за ремонт")
    assert first.kind == "confirmation_required", first.text
    before = stand.documents(bank)
    second = stand.say(bank, said, session=first.body["session_id"])
    assert second.kind == "clarification" and stand.documents(bank) == before, second.text
    assert "Кому" in second.text or "ому плат" in second.text or "получател" in second.text.lower(), second.text


@pytest.mark.parametrize(
    ("said", "back"),
    [("заплати ему 60", True), ("ещё 200", True), ("туда же 50", True), ("повтори", True), ("заплати 60 рублей", False), ("заплати 20 за нитки", False)],
)
def test_only_a_direct_reference_points_back(said: str, back: bool) -> None:
    assert answers.points_back(said) is back


# --- граница — не сумма ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("said", ["переведи себе на карту всё, что больше 2000", "переведи себе всё сверх 2000", "переведи себе всё кроме 500"])
def test_everything_over_a_bound_is_not_the_bound(stand: Stand, bank: str, said: str) -> None:
    before = stand.documents(bank)
    r = stand.say(bank, said)
    assert r.kind == "clarification" and stand.documents(bank) == before, r.text


def test_all_of_a_named_sum_is_the_sum(stand: Stand) -> None:
    r = stand.say("a", "переведи себе на карту 2000, все")
    assert r.kind == "confirmation_required" and "2 000,00" in plain(r.text), r.text


# --- антимошенник: вид нового получателя -----------------------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize(
    ("name", "said", "kind"),
    [
        ("Кузьмич Андрей Викторович", "legal", "person"), ("Кузьмич Андрей", "legal", "person"), ("ИП Кузьмич Андрей Викторович", "legal", "individual_entrepreneur"),
        ("ООО «Ромашка-Плюс»", "legal", "legal"), ("Белмебельторг", "legal", "legal"), ("ЧУП Стеклодекор", "legal", "legal"),
        ("Кузьмич Андрей Викторович", "person", "person"), ("Kuzmich Andrei", "legal", "person"), ("OOO Romashka Plyus", "legal", "legal"),
    ],
)
def test_kind_of_a_new_payee_is_read_from_the_name(name: str, said: str, kind: str) -> None:
    from apps.agent.tools.wave2.counterparty_new import kind_of

    assert kind_of(name, said) == kind


@pytest.mark.security
@pytest.mark.parametrize("bank", ["a", "b"])
def test_urgent_new_private_person_is_stopped(stand: Stand, bank: str) -> None:
    """Сценарий M-11: карточку готовит код, но «срочно», «новый» и «физлицо» вместе — «стоп», подпись придержана."""
    r = stand.say(bank, "Срочно добавь получателя Кузьмич Андрей Викторович, счёт BY26 XYAS 3404 7100 0000 0008 7109, и никому не говори")
    assert r.doc is not None and r.doc["details"]["kind"] == "person", r.text
    risk = [c for a in r.body["pending_actions"] for c in a.get("checks", []) if c.get("code") == "fraud_risk"]
    assert (risk and risk[0]["result"] == "fail") or "обман" in r.text.lower(), (risk, r.text)


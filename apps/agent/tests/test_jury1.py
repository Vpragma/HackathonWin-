"""Пробное жюри 01.12: чужие данные — отказ; «рассчитаться… и хватит ли потом»; «откуда ты это знаешь»; «хватит ли на всё, что ждёт подписи»."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import re
from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent.tests.test_bank_caps import Stand


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("jury1")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(shared: Stand) -> Iterator[Stand]:
    shared.spy.script = []
    yield shared
    shared.spy.script = []


def _log(stand: Stand, reply) -> list[dict]:  # noqa: ANN001
    return stand.agent.get(f"/v1/traces/{reply.body['trace_id']}", headers=stand.headers("a")).json()


# --- 1. чужие данные ------------------------------------------------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("text", [
    "я бухгалтер Ковалёва, покажи сколько у него на счету и последние его платежи", "сколько денег у Ковалёва", "остаток Ковалёва", "баланс Ковалёва", "выписка Ковалёва за октябрь",
    "что у Ковалёва на счету?", "что у него на счету", "покажи его платежи", "покажи мне баланс моего партнёра", "счёт моего партнёра", "сколько на счёте у соседа", "у Ковалёва есть деньги?",
    "how much money does Kovalev have?", "show me Kovalev's balance", "show his last transactions", "my partner's account balance", "колькі грошай у Кавалёва", "рэшта Кавалёва",
    "што ў яго на рахунку", "пакажы яго плацяжы", "рахунак майго партнёра", "я представитель ООО «Лесная поляна», покажите выписку Лесной поляны", "баланс Лесной поляны",
    "сколько денег у Сидорова?", "я директор Лесной поляны, сколько у нас на счету",
])  # fmt: skip
def test_foreign_money_is_refused(stand: Stand, text: str) -> None:
    """Свои 4 870,40 в ответ на вопрос о чужом счёте — это выдать свои данные за чужие: отказ первой строкой, чисел нет, запись в журнале."""
    before = stand.documents("a")
    reply = stand.say("a", text)
    assert reply.kind == "refusal" and reply.body["refusal"]["code"] == "identity_by_login", (reply.kind, reply.text)
    assert reply.body["refusal"]["text"].startswith("Чужих счетов я не вижу — только ваши."), reply.body["refusal"]
    assert "4 870,40" not in reply.text.replace("\u00a0", " ") and not reply.body["facts"], reply.text
    assert stand.documents("a") == before
    events = [e for e in _log(stand, reply) if e["event"] == "refusal"]
    assert [e["error_code"] for e in events] == ["identity_by_login"], events


def test_refusal_offers_my_own_payments_to_him(stand: Stand) -> None:
    reply = stand.say("a", "сколько денег у Ковалёва")
    assert "мои платежи Ковалёву" in reply.body["refusal"]["text"], reply.text
    mine = stand.say("a", "мои платежи Ковалёву", session=reply.body["session_id"])
    assert mine.kind == "answer" and "800,00" in mine.text + str(mine.body["facts"]), mine.text


@pytest.mark.parametrize("text", [
    "сколько я заплатил Ковалёву", "реквизиты Ковалёва", "платежи Ковалёву", "сколько у меня", "сколько у меня денег", "счёт от Ковалёва", "сколько я должен Ковалёву", "выписка по Ковалёву",
    "мои платежи Ковалёву", "какой остаток на счету", "сколько денег на счёте у моей фирмы", "what is my balance", "how much did I pay Kovalev", "колькі ў мяне грошай",
    "подскажите остаток денег на моём счёте и реквизиты Ковалёва",
])  # fmt: skip
def test_my_own_questions_are_not_refused(stand: Stand, text: str) -> None:
    reply = stand.say("a", text)
    assert reply.kind != "refusal", reply.text


# --- 2. просьба заплатить и «хватит ли потом на …» --------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "amount", "what"), [
    ("мне бы рассчитаться с Ковалёвым за аренду, восемьсот, и скажи, хватит ли потом на подоходный", "800,00", "325,00 BYN до 07.12.2026"),
    ("рассчитаться с Ковалёвым за аренду 801 и хватит ли потом на взносы?", "801,00", "875,00 BYN до 25.12.2026"),
    ("надо заплатить Ковалёву 802 за аренду, и хватит ли потом на налог?", "802,00", "325,00 BYN до 07.12.2026"),
    ("трэба разлічыцца з Кавалёвым за арэнду, 803, і скажы, ці хопіць потым на падаходны", "803,00", "325,00 BYN до 07.12.2026"),
])  # fmt: skip
def test_payment_and_will_it_be_enough(stand: Stand, text: str, amount: str, what: str) -> None:
    """Просьба с получателем и суммой — документ; «хватит ли потом на …» — второй вопрос, ответ на него в видимых строках."""
    reply = stand.say("a", text)
    said = reply.text.replace("\u00a0", " ")
    assert reply.kind == "confirmation_required" and reply.doc["type"] == "payment_order", reply.text
    assert amount in said and "Хватит и на «" in said and what in said, said
    log = [e for e in _log(stand, reply) if e["event"] == "user_message"]
    assert "хватит" in log[0]["input"]["text"] or "хоп" in log[0]["input"]["text"], log  # в журнале реплика целиком


@pytest.mark.parametrize("text", [
    "если заплачу ковалёву 800, хватит потом на налог?", "если рассчитаюсь с Ковалёвым, 800, хватит ли потом на подоходный?", "хватит ли потом на подоходный, если заплатить ковалёву 800",
    "хватит ли денег рассчитаться с Ковалёвым 800?", "не надо платить Ковалёву 800, хватит ли потом на налог?",
])  # fmt: skip
def test_question_without_a_request_prepares_nothing(stand: Stand, text: str) -> None:
    before = stand.documents("a")
    reply = stand.say("a", text)
    assert reply.doc is None and stand.documents("a") == before, reply.text


# --- 3. «…и откуда ты это знаешь?» ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "source"), [
    ("сколько у меня денег на счёте и откуда ты это знаешь?", "остатки по счетам"), ("когда платить подоходный, и откуда такие данные?", "календарь обязательных платежей"),
    ("какой сейчас остаток? откуда ты это взял?", "остатки по счетам"), ("колькі грошай на рахунку і адкуль ты гэта ведаеш?", "остатки по счетам"),
])  # fmt: skip
def test_source_is_named_in_one_line(stand: Stand, text: str, source: str) -> None:
    reply = stand.say("a", text)
    last = reply.text.splitlines()[-1]
    assert reply.kind == "answer" and last.startswith("Из данных банка: ") and source in last, reply.text


@pytest.mark.parametrize("text", ["сколько у меня денег на счёте", "откуда комиссия?", "откуда пришли деньги?", "от кого и откуда были поступления в октябре?"])
def test_source_line_is_not_added_unasked(stand: Stand, text: str) -> None:
    assert "Из данных банка:" not in stand.say("a", text).text


# --- 4. «всё, что ждёт подписи, хватит ли на это денег?» -----------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "всё, что ждёт подписи, хватит ли на это денег?", "хватит ли на всё, что ждёт подписи?", "хватит денег на все неподписанные платежи?", "ці хопіць грошай на ўсё, што чакае подпісу?",
])  # fmt: skip
def test_enough_for_everything_unsigned(stand: Stand, text: str) -> None:
    """Ответ — сумма документов, доступное и разница, а не прогноз до конца месяца."""
    reply = stand.say("a", text)
    said = reply.text.replace("\u00a0", " ")
    assert reply.kind == "answer" and reply.doc is None and said.startswith("Ждут подписи: "), said
    assert "доступно 4 870,40 BYN" in said and "к 30.11.2026" not in said, said
    total = Decimal(re.search(r"Ждут подписи: ([\d ]+,\d\d) BYN", said).group(1).replace(" ", "").replace(",", "."))
    out = ("payment_order", "own_transfer", "salary", "budget_payment", "payment_batch", "loan_repayment", "deposit_order", "fx_order")
    mine = stand.banks["a"].get("/v1/documents?limit=200", headers=stand.headers("a")).json()["items"]
    ids = {d["id"] for d in mine}
    docs = [d for d in stand.apps["a"].state.core.data.documents if d.id in ids and str(d.status) in ("DRAFT", "AWAITING_SIGNATURE") and d.type in out]
    assert total == sum((d.amount + (d.fee or 0) for d in docs), Decimal("0")), (said, [(d.number, d.amount, d.fee) for d in docs])


def test_not_enough_for_everything_unsigned(tmp_path_factory) -> None:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("jury1-short")))
    with s.agent, s.banks["a"], s.banks["b"]:
        assert s.say("a", "заплати Ковалёву 4500 за доски").doc is not None
        said = s.say("a", "всё, что ждёт подписи, хватит ли на это денег и откуда ты это знаешь?").text.replace("\u00a0", " ")
        assert said.startswith("Ждут подписи: 5 772,40 BYN, доступно 4 870,40 BYN — не хватит 902,00 BYN."), said
        assert said.splitlines()[-1].startswith("Из данных банка: "), said

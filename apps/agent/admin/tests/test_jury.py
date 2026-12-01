"""Пробное жюри 01.12: встречный вопрос посреди «кому платим?», ответ с новой суммой, «добавь в назначение».

Оба банка, встроенные правила; где нужно — «модель» со своими вызовами. На каждую фразу — и обратная.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

import pytest

from apps.agent.admin.tests.test_again import made
from apps.agent.admin.tests.test_cancel_target import Banks, Guest
from apps.agent.core import corrections, meanwhile
from apps.agent.llm.base import ToolCall
from apps.agent.tools.periods import resolve_period

ASK = {"a": "заплати стройдреву 500 за доски", "b": "заплати гурко 500 за аренду"}


@pytest.fixture(scope="module")
def banks(tmp_path_factory):
    b = Banks(tmp_path_factory.mktemp("jury"))
    with b.client:
        yield b


@pytest.fixture(params=["a", "b"])
def guest(banks, request):
    g = Guest(banks, request.param)
    yield g
    g.model.script = []


def sums(text: str) -> list[Decimal]:
    return [Decimal(re.sub(r"\s", "", m).replace(",", ".")) for m in re.findall(r"\d[\d\s]*,\d\d", text.replace("\xa0", " "))]


def card(guest: Guest, done: dict[str, Any]) -> Any:
    if done["kind"] == "clarification":  # банк Б спрашивает код назначения
        done = guest.press("o2")
    (doc,) = made(guest, done)
    return doc


# --- 1: встречный вопрос посреди «кому платим?» ------------------------------------------------------------------------------------------
COUNTER = ["погоди, а сколько я им обоим заплатил за осень?", "скока им ушло за год", "а колькі я ім заплаціў за восень?", "стоп, сколько я им всего перевёл?", "на какую сумму я им платил в этом году"]


@pytest.mark.parametrize("said", COUNTER)
def test_counter_question_is_answered_and_the_question_returns(guest, said):
    asked = guest.send(ASK[guest.name])
    assert asked["kind"] == "clarification" and "Кому платим?" in asked["summary"]
    had = guest.waiting()
    done = guest.send(said)
    assert done["kind"] == "answer" and "Вернёмся к делу" in done["summary"] and "Кому платим?" in done["summary"], done["summary"]
    assert [o["label"] for o in done["options"]] == [o["label"] for o in asked["options"]] and guest.waiting() == had
    assert [s["operation"] for s in done["steps"]] == ["search_transactions"]
    got = sums(done["summary"].split("\n")[0])
    if len(got) > 1:
        assert got[0] == sum(got[1:], Decimal("0")), done["summary"]
    doc = card(guest, guest.press("o1"))  # и прежнее дело продолжается
    assert str(doc.amount) == "500.00"


def test_counter_question_about_one_of_them(guest):
    asked = guest.send(ASK[guest.name])
    done = guest.send("а сколько я первому платил?")
    name = asked["options"][0]["label"].split(",")[0]
    other = asked["options"][1]["label"].split(",")[0]
    assert name in done["summary"] and other not in done["summary"].split("Вернёмся")[0], done["summary"]
    assert str(card(guest, guest.send("второму")).amount) == "500.00"


def test_counter_question_names_the_whole_autumn(banks):
    """«За осень» — три месяца, а не последние 30 дней; каждому и вместе, числа сходятся."""
    g = Guest(banks, "a")
    g.send(ASK["a"])
    said = g.send("погоди, а сколько я им обоим заплатил за осень?")["summary"].replace("\xa0", " ")
    assert "С 01.09.2026 по 30.11.2026" in said and "Стройдрев" in said and "СтройДревПром" in said
    total, *parts = sums(said.split("\n")[0])
    assert total == sum(parts) and len(parts) == 2 and total > 0


@pytest.mark.parametrize(("said", "a", "b"), [("за осень", "2026-09-01", "2026-11-30"), ("этой осенью", "2026-09-01", "2026-11-30"), ("за лето", "2026-06-01", "2026-08-31"), ("прошлой осенью", "2025-09-01", "2025-11-30"), ("за зиму", "2026-12-01", "2026-12-01"), ("весной", "2026-03-01", "2026-05-31")])
def test_season_is_three_months(said, a, b):
    from datetime import date

    p = resolve_period(f"сколько я заплатил {said}", date(2026, 12, 1))
    assert (p.date_from.isoformat(), p.date_to.isoformat(), p.explicit) == (a, b, True)


def test_counter_question_that_ends_with_the_same_question_is_said_plainly(guest):
    """Модель на встречный вопрос снова ищет получателя: тот же вопрос слово в слово не повторяется."""
    asked = guest.send(ASK[guest.name])
    word = "стройдрев" if guest.name == "a" else "гурко"
    guest.model.script = [ToolCall(id="m1", name="find_counterparty", arguments={"query": word})]
    done = guest.send("погоди, а кто из них делает нам двери?")
    assert done["summary"] != asked["summary"] and not done["pending_actions"], done["summary"]


@pytest.mark.parametrize("said", ["первому", "второму", "первому, пожалуйста"])
def test_plain_answer_still_picks(guest, said):
    guest.send(ASK[guest.name])
    assert str(card(guest, guest.send(said)).amount) == "500.00"


# --- 2: вариант и новая сумма в одном ответе -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["первому, и не пятьсот, а сколько он выставил по счёту", "первому, сумма по счёту", "первому, столько, сколько он выставил", "первому и сумму возьми из счёта"])
def test_sum_is_taken_from_the_only_unpaid_invoice(banks, said):
    g = Guest(banks, "a")
    g.send(ASK["a"])
    done = g.send(said)
    doc = card(g, done)
    assert "Стройдрев" in done["summary"] and "СтройДревПром" not in done["summary"] and doc.amount != Decimal("500") and "№" in doc.purpose
    assert "Сумму взял из счёта" in done["summary"] and doc.amount in sums(done["summary"]), done["summary"]


@pytest.mark.parametrize("said", ["первому, и не пятьсот, а сколько он выставил по счёту", "второму, сумма по счёту"])
def test_no_invoice_is_a_question_about_the_sum(banks, said):
    g = Guest(banks, "b")
    g.send(ASK["b"])
    had = g.waiting()
    asked = g.send(said)
    if asked["kind"] != "clarification" or "еоплаченных счетов" not in asked["summary"]:
        doc = card(g, asked)  # неоплаченный счёт у этого получателя нашёлся: тогда сумма — его
        assert doc.amount != Decimal("500") and "№" in doc.purpose
        return
    assert g.waiting() == had and [o["id"] for o in asked["options"]][-1] == "other" and "500,00" in asked["options"][0]["label"].replace("\xa0", " ")
    doc = card(g, g.send("450 за аренду"))
    assert str(doc.amount) == "450.00"


@pytest.mark.parametrize("said", ["второму 450", "второму, но 450", "второму, и не 500, а 450", "второму, только 450 рублей", "другому, 450"])
def test_option_by_its_place_and_a_new_sum(guest, said):
    asked = guest.send(ASK[guest.name])
    second = asked["options"][1]["label"].split(",")[0]
    done = guest.send(said)
    doc = card(guest, done)
    assert str(doc.amount) == "450.00" and (second in done["summary"] or second in str(guest.last)), done["summary"]


def test_city_is_not_known(guest):
    asked = guest.send(ASK[guest.name])
    done = guest.send("тому, что из Минска")
    assert done["kind"] == "clarification" and "Города получателей в справочнике нет" in done["summary"]
    assert [o["label"] for o in done["options"]] == [o["label"] for o in asked["options"]]


@pytest.mark.parametrize("said", ["а если первому 450?", "первому и второму по 450"])
@pytest.mark.security
def test_unclear_place_is_not_taken_as_the_first(guest, said):
    """Вопрос «а если…» документа не готовит; из двух названных один молча не выбирается."""
    before = guest.waiting()
    guest.send(ASK[guest.name])
    done = guest.send(said)
    assert len(guest.waiting() - before) != 1, (done["kind"], done["summary"])


# --- 3: «добавь в назначение» ------------------------------------------------------------------------------------------------------------------
ADD = [("пусть будет 850 и добавь в назначение „за декабрь“", "850.00", "за декабрь"), ("добавь в назначение за декабрь", "800.00", "за декабрь"),
       ("в назначение добавь «за декабрь»", "800.00", "за декабрь"), ("назначение дополни: за декабрь", "800.00", "за декабрь"), ("допиши в назначение договор 15", "800.00", "договор 15")]  # fmt: skip


@pytest.mark.parametrize(("said", "amount", "tail"), ADD)
def test_words_are_added_to_the_purpose(guest, said, amount, tail):
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    old = card(guest, guest.send(f"заплати {who} 800 за аренду помещения"))
    done = guest.send(said)
    doc = card(guest, done)
    assert str(doc.amount) == amount and doc.purpose.startswith(old.purpose.rstrip(" .")) and doc.purpose.endswith(tail), doc.purpose
    assert str(old.number) in guest.cancelled()


@pytest.mark.parametrize("said", ["поменяй назначение на уборку", "назначение: уборка"])
def test_replacing_the_purpose_still_replaces(guest, said):
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    guest.send(f"заплати {who} 800 за аренду помещения")
    assert "аренду" not in card(guest, guest.send(said)).purpose


def test_adding_money_is_not_adding_words(guest):
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    old = card(guest, guest.send(f"заплати {who} 800 за аренду помещения"))
    doc = card(guest, guest.send("добавь ещё 50"))
    assert str(doc.amount) == "850.00" and doc.purpose == old.purpose


@pytest.mark.parametrize(("old", "add", "whole"), [("Оплата аренды", "за декабрь", "Оплата аренды за декабрь"), ("Аренда по договору № 12-А. Без НДС", "за декабрь", "Аренда по договору № 12-А. Без НДС, за декабрь"), ("", "за декабрь", "за декабрь"), ("Оплата аренды.", "договор 15", "Оплата аренды, договор 15")])
def test_joined_purpose(old, add, whole):
    assert corrections.joined_purpose(old, add) == whole


@pytest.mark.parametrize("said", ["а можно добавить в назначение месяц?", "добавь получателя", "добавь ещё 50"])
def test_not_every_add_is_about_the_purpose(said):
    assert corrections.add_purpose(said) is None


def test_ordinal_is_read_without_sums():
    assert meanwhile._without_sums("второму 2 рубля").strip() == "второму"


# --- подсказка первого экрана и строки таблицы кнопок (npm run test:site, 01.12 утром) ------------------------------------------------------
FIND = "Какой платёж найти? Назовите сумму, получателя или дату."


@pytest.mark.parametrize("said", ["Найти платёж", "найди платёж", "найди мне какой-нибудь перевод", "надо найти операцию", "найти платеж!"])
def test_find_a_payment_is_a_question(guest, said):
    """Чип первого экрана «Найти платёж» отвечал общей справкой."""
    had = guest.waiting()
    asked = guest.send(said)
    assert asked["kind"] == "clarification" and asked["summary"] == FIND and guest.waiting() == had, asked["summary"]


@pytest.mark.parametrize("said", ["30.11.2026", "вчера", "{who}", "800"])
def test_answer_to_which_payment_is_searched(guest, said):
    guest.send("Найти платёж")
    done = guest.send(said.format(who="ковалёву" if guest.name == "a" else "гурко павлу"))
    assert done["kind"] == "answer" and [s["operation"] for s in done["steps"]] == ["search_transactions"] and not done["pending_actions"], done["summary"]
    assert "Посмотрел выписку" in done["summary"] or "BYN" in done["summary"]


@pytest.mark.parametrize("said", ["ромашке", "абракадабра"])
def test_unknown_answer_to_which_payment_is_asked_again(guest, said):
    guest.send("Найти платёж")
    done = guest.send(said)
    assert done["kind"] == "clarification" and FIND in done["summary"], done["summary"]


def test_other_request_instead_of_which_payment(guest):
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    guest.send("Найти платёж")
    assert str(card(guest, guest.send(f"заплати {who} 50 за аренду")).amount) == "50.00"
    guest.send("Найти платёж")
    assert "ничего не делаю" in guest.send("не надо")["summary"]


@pytest.mark.parametrize("said", ["найди платёж ковалёву", "найди контрагента Пупкинзон", "найди платёж на 800"])
def test_named_payment_is_not_asked_about(banks, said):
    assert FIND not in Guest(banks, "a").send(said)["summary"]


@pytest.mark.parametrize("said", ["что по кредитам", "что там с кредитами?", "як там па крэдытах", "ну что по кредитам"])
def test_credits_in_short_ask_which(banks, said):
    g = Guest(banks, "a")
    asked = g.send(said)
    assert asked["kind"] == "clarification" and [o["label"] for o in asked["options"]] == ["Мой кредит", "Предложения банка"], asked["summary"]
    assert [s["operation"] for s in g.press("o1")["steps"]] == ["get_loan_info"]


@pytest.mark.parametrize("said", ["что у меня по кредитам", "что по моему кредиту", "что там с моим кредитом?"])
def test_own_credit_is_shown_at_once(banks, said):
    done = Guest(banks, "a").send(said)
    assert done["kind"] == "answer" and [s["operation"] for s in done["steps"]] == ["get_loan_info"], done["summary"]


@pytest.mark.parametrize("said", ["что по кредитам", "что у меня по кредитам", "какие кредиты доступны"])
def test_bank_without_credits_says_so(banks, said):
    done = Guest(banks, "b").send(said)
    assert done["kind"] == "answer" and "кредитов нет" in done["summary"], done["summary"]


@pytest.mark.parametrize("said", ["заплати кредитору ковалёву 50 за аренду", "внеси досрочно 2000 по кредиту"])
def test_word_like_credit_is_not_the_question(banks, said):
    assert "Показать ваш кредит" not in Guest(banks, "a").send(said)["summary"]


def test_why_this_sum_when_the_person_named_it(guest):
    """«а почему 250?» отвечало только о комиссии: спрашивали про сумму, а её назвал сам человек."""
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    card(guest, guest.send(f"заплати {who} 250 за аренду"))
    done = guest.send("а почему 250?")
    lines = done["summary"].replace("\xa0", " ").split("\n")
    assert done["kind"] == "answer" and lines[0] == "Сумму назвали вы: 250,00 BYN." and "250,00" in lines[1] and not done["options"], done["summary"]


@pytest.mark.parametrize("said", ["а почему столько?", "откуда комиссия?"])
def test_other_why_is_answered_as_before(guest, said):
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    card(guest, guest.send(f"заплати {who} 250 за аренду"))
    assert "Сумму назвали вы" not in guest.send(said)["summary"]


def test_sum_from_the_invoice_is_not_yours(banks):
    """Сумму взяли из счёта: «её назвали вы» было бы неправдой."""
    g = Guest(banks, "a")
    g.send(ASK["a"])
    doc = card(g, g.send("первому, сумма по счёту"))
    assert "Сумму назвали вы" not in g.send(f"а почему {doc.amount:.0f}?")["summary"]


def test_another_sum_is_still_asked_with_buttons(guest):
    who = "ковалёву" if guest.name == "a" else "гурко павлу"
    card(guest, guest.send(f"заплати {who} 250 за аренду"))
    asked = guest.send("я же просил 240")
    assert [o["id"] for o in asked["options"]] == ["fix", "keep"]
    assert str(card(guest, guest.press("fix")).amount) == "240.00"

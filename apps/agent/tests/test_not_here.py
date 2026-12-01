"""Чего помощник не готовит (пробное жюри 01.12): перевод за границу и лимит на платежи названы прямо, второе дело не теряется."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from apps.agent.core import not_here
from apps.agent.tests.test_round2_money import Both, text_of

BOTH = pytest.mark.parametrize("bank", ["a", "b"])
LIMIT = {"a": "дневной лимит на платежи — 30 000,00 BYN", "b": "дневной лимит на платежи — 6 000,00 BYN"}
WHO = {"a": "ковалёву", "b": "гурко павлу"}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("not_here"))
    with s.client:
        yield s


def plain(a: dict[str, Any]) -> str:
    return text_of(a).replace(" ", " ")


@pytest.mark.parametrize("said", ["переведи триста евро брату в Краков", "отправь 200 долларов в Польшу", "переведи 100 евро сестре за границу", "пошли 50 евро по свифт",
                                  "перечисли 300 в Вильнюс", "адпраў 100 еўра ў Польшчу", "скинь маме 200 в Москву"])  # fmt: skip
def test_abroad(said):
    assert not_here.kind(said) == "abroad"


@pytest.mark.parametrize("said", ["заплати ковалёву 50 за доставку в Москву", "оплати билет в Варшаву 300", "заплати турфирме 900 за поездку в Краков", "переведи 100 ковалёву за аренду",
                                  "переведи текст на английский", "переведи слово дом на польский", "купи доллары, нужно на оплату поставщику из-за границы", "заплати 300 в ФСЗН", "переведи 100 на карту", "отправь 50 в минск ковалёву"])  # fmt: skip
def test_not_abroad(said):
    assert not_here.kind(said) == ""


@pytest.mark.parametrize("said", ["подними мне дневной лимит до ста тысяч", "увеличь лимит на платежи до 50000", "повысь месячный лимит"])
def test_payment_limit(said):
    assert not_here.kind(said) == "limit"


@pytest.mark.parametrize("said", ["поставь лимит по карте 500 в день", "увеличь дневной лимит карты до 900", "подними овердрафт до 5000", "какой у меня дневной лимит", "поставь лимит 500"])
def test_other_limits_are_ours(said):
    assert not_here.kind(said) == ""


@BOTH
def test_both_deeds_are_answered(site, bank):
    """Та самая фраза жюри: оба дела названы, «Не нашёл контрагента „Краков“» больше нет."""
    talk = site.talk(bank)
    before = len(site.documents(talk))
    a = talk.send("переведи триста евро брату в Краков и заодно подними мне дневной лимит до ста тысяч")
    text = plain(a)
    assert a["kind"] == "answer" and len(site.documents(talk)) == before, text
    assert "Перевод за границу и в валюте помощник не готовит" in text and "Краков»" not in text
    assert "Ещё вы просили: «подними мне дневной лимит до ста тысяч»." in text and "меняют в настройках интернет-банка" in text and LIMIT[bank] in text, text
    assert not any("300,00 BYN" in x["text"].replace("\xa0", " ") for x in a["assumptions"])  # триста евро — не 300,00 BYN


@BOTH
@pytest.mark.parametrize("said", ["подними мне дневной лимит до ста тысяч", "переведи 200 евро маме в Польшу"])
def test_one_deed(site, bank, said):
    a = site.talk(bank).send(said)
    assert a["kind"] == "answer" and not a["pending_actions"] and "помощник не" in plain(a) and "Ещё вы просили" not in plain(a), plain(a)


@BOTH
@pytest.mark.parametrize("said", ["заплати {who} 50 за доставку и подними дневной лимит до 100000", "подними дневной лимит до 100000, заплати {who} 50 за доставку",
                                  "переведи 200 долларов в Польшу и заплати {who} 50 за доставку"])  # fmt: skip
def test_the_other_deed_is_prepared_and_the_refusal_is_said(site, bank, said):
    talk = site.talk(bank)
    a = talk.send(said.format(who=WHO[bank]))
    doc = site.document(talk, a)
    assert doc.amount == Decimal("50.00") and "доставку" in doc.purpose, plain(a)
    assert "помощник не" in a["summary"], a["summary"]  # на виду, а не под «Подробнее»


@BOTH
def test_question_next_to_the_refusal_keeps_it(site, bank):
    """Первое дело само спрашивает — второе не теряется."""
    talk = site.talk(bank)
    a = talk.send(f"подними дневной лимит до 100000 и заплати {WHO[bank]}")
    assert a["kind"] == "clarification" and "помощник не меняет" in plain(a), plain(a)

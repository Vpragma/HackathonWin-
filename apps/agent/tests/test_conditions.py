"""Условие рядом с «как в прошлый раз» (пробное жюри 01.12): учтено — показано строкой; не учтено — документа нет, вопрос."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from decimal import Decimal as D
from typing import Any

import pytest

from apps.agent.core import intent
from apps.agent.tests.test_round2_money import Both, text_of
from apps.agent.tools import conditions

BOTH = pytest.mark.parametrize("bank", ["a", "b"])
STAFF = [("n", "Новик Игорь Васильевич", D("1400.00")), ("z", "Жук Марина Олеговна", D("1100.00"))]
# банк → (как назвать сотрудника, его номер в ведомости, сумма прошлого раза, итог прошлого раза, имена через «и»)
PEOPLE = {"a": ("новику", "Новик", D("1400.00"), "2 500,00", "Новик и Жук"), "b": ("климовичу", "Климович", D("1650.00"), "2 630,00", "Климович и Лис")}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("conditions"))
    with s.client:
        yield s


def plain(a: dict[str, Any]) -> str:
    return text_of(a).replace(" ", " ")


def rows(site: Both, talk: Any, a: dict[str, Any]) -> list[D]:
    return [D(str(i["amount"])) for i in site.document(talk, a).details["items"]]


def tail(text: str) -> str:
    return conditions.tail(intent.normalize_money(text, about_money=True)[0])


# --- разбор ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("said", "changes"), [
    ("зарплату как в прошлый раз, но новику на полтинник больше", {"n": D("1450")}), ("зарплату как обычно, только Новику 1300", {"n": D("1300")}),
    ("выплати зарплату кроме жук", {"z": None}), ("выплати зарплату без Новика", {"n": None}), ("зарплату, за исключением марины", {"z": None}),
    ("зарплату как в прошлом месяце плюс премия 100 новику", {"n": D("1500")}), ("зарплату как в прошлый раз, только Новик +50", {"n": D("1450")}),
    ("зарплату, только новику на 50 больше, а жук на 20 меньше", {"n": D("1450"), "z": D("1080")}), ("зарплату как обычно, но игорю минус 100", {"n": D("1300")}),
    ("зарплату всем на сотню больше, как в прошлый раз", {"n": D("1500"), "z": D("1200")}),
])  # fmt: skip
def test_understood(said, changes):
    asked = conditions.people(tail(said), STAFF)
    assert asked.clear and {k: None if v is None else D(v) for k, v in asked.changes.items()} == changes, (tail(said), asked)


@pytest.mark.parametrize(("said", "unknown"), [
    ("зарплату как в прошлый раз, только Савицкому на полтинник больше", "Савицкого"), ("зарплату, но Ковалёву не плати", "Ковалёву"),
    ("зарплату, только не раньше пятого", ""), ("зарплату как обычно, но на 20 меньше", ""), ("зарплату, только половину", ""),
    ("зарплату, но новику и жук по-другому", None), ("зарплату, плюс аванс", ""), ("зарплату, кроме новика и жук", ""),
])  # fmt: skip
def test_not_understood(said, unknown):
    asked = conditions.people(tail(said), STAFF)
    assert not asked.clear and not asked.changes, (tail(said), asked)
    assert unknown is None or asked.unknown == unknown, asked


@pytest.mark.parametrize("said", ["выплати зарплату за ноябрь", "зарплату как в прошлый раз", "выплати зарплату, плюс покажи остаток", "зарплату, только быстро",
                                  "выплати зарплату без задержек", "зарплату, но сначала скажи сколько", "повтори платёж бухгалтеру без НДС"])  # fmt: skip
def test_no_condition(said):
    assert tail(said) == ""


# --- зарплата ----------------------------------------------------------------------------------------------------------------
@BOTH
def test_nobody_with_such_a_name_is_a_question(site, bank):
    _, _, _, total, names = PEOPLE[bank]
    talk = site.talk(bank)
    before = len(site.documents(talk))
    a = talk.send("отправь зарплату как в прошлый раз, только Савицкому на полтинник больше")
    assert a["kind"] == "clarification" and not a["pending_actions"] and len(site.documents(talk)) == before
    assert f"В ведомости {names}, Савицкого нет. Подготовить как в прошлый раз — {total} BYN, или изменить суммы?" in plain(a)
    b = talk.press("o1")
    assert f"{site.document(talk, b).amount:,.2f}".replace(",", " ").replace(".", ",") == total and "не учтено" in plain(b), plain(b)


@BOTH
def test_change_the_sums_by_the_button(site, bank):
    who, name, was, _, _ = PEOPLE[bank]
    talk = site.talk(bank)
    talk.send("отправь зарплату как в прошлый раз, только Савицкому на полтинник больше")
    asked = talk.press("o2")
    assert asked["kind"] == "clarification" and "Кому какую сумму" in plain(asked)
    a = talk.send(f"{who} на 50 больше")
    assert rows(site, talk, a)[0] == was + 50 and "как вы сказали" in a["summary"] and name in a["summary"], plain(a)


@BOTH
@pytest.mark.parametrize(("cond", "delta"), [("только {who} на полтинник больше", 50), ("но {who} на 20 меньше", -20), ("плюс премия 100 {who}", 100)])
def test_known_person_is_counted_and_shown(site, bank, cond, delta):
    who, name, was, _, _ = PEOPLE[bank]
    talk = site.talk(bank)
    a = talk.send("отправь зарплату как в прошлый раз, " + cond.format(who=who))
    sums = rows(site, talk, a)
    doc = site.document(talk, a)
    assert sums[0] == was + delta and doc.amount == sum(sums), plain(a)
    shown = f"{was + delta:,.2f}".replace(",", " ").replace(".", ",")
    assert f"{shown} BYN вместо" in a["summary"].replace("\xa0", " ") and name in a["summary"], a["summary"]
    assert any(c["code"] == "salary_changes" for c in a["checks"])  # и на карточке подписи
    assert plain(a).count("Осталось подписать") == 1


@BOTH
def test_person_without_a_payment(site, bank):
    _, name, was, _, _ = PEOPLE[bank]
    talk = site.talk(bank)
    a = talk.send(f"выплати зарплату как обычно, кроме {name}а" if bank == "a" else f"выплати зарплату как обычно, кроме {name}а")
    sums = rows(site, talk, a)
    assert len(sums) == 1 and was not in sums and "без выплаты — как вы сказали" in a["summary"], plain(a)


@BOTH
@pytest.mark.parametrize("said", ["отправь зарплату как в прошлый раз", "выплати зарплату за ноябрь", "выплати зарплату как обычно, только быстро"])
def test_plain_salary_is_as_before(site, bank, said):
    talk = site.talk(bank)
    a = talk.send(said)
    assert rows(site, talk, a)[0] == PEOPLE[bank][2] and "вашими изменениями" not in plain(a) and "Условие" not in plain(a)


# --- повтор ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("said", "amount"), [("повтори платёж бухгалтеру, но на 20 больше", "270.00"), ("повтори платёж бухгалтеру, только на полтинник меньше", "200.00"),
                                              ("повтори платёж бухгалтеру, но 90", "90.00"), ("повтори платёж бухгалтеру, плюс 10", "260.00")])  # fmt: skip
def test_repeat_with_another_sum(site, said, amount):
    talk = site.talk("a")
    a = talk.send(said)
    doc = site.document(talk, a)
    assert f"{doc.amount:.2f}" == amount and "вместо 250,00 BYN" in plain(a), plain(a)


@pytest.mark.parametrize("cond", ["только завтра", "но с валютного счёта", "только частями", "но не всю сумму"])
def test_repeat_with_a_strange_condition_asks(site, cond):
    talk = site.talk("a")
    before = len(site.documents(talk))
    a = talk.send(f"повтори платёж бухгалтеру, {cond}")
    assert a["kind"] == "clarification" and len(site.documents(talk)) == before and cond in plain(a), plain(a)
    assert f"{site.document(talk, talk.press('o1')).amount:.2f}" == "250.00"


# --- пакет -------------------------------------------------------------------------------------------------------------------
PAY = {"all": "оплати все счета до пятницы"}


def payees(site: Both, talk: Any, a: dict[str, Any]) -> set[str]:
    return {i["counterparty_id"].rsplit("_", 1)[0] for i in site.document(talk, a).details["items"]}


@pytest.mark.parametrize("cond", ["кроме стеклодекора", "без Стеклодекора", "но стеклодекору не плати", "кроме стеклодекора, и оставь 1000", "но оставь 1000, кроме стеклодекора"])
def test_batch_without_a_payee(site, cond):
    talk = site.talk("a")
    a = talk.send(f"{PAY['all']}, {cond}")
    got = payees(site, talk, a)
    assert "cp_steklodekor" not in got and len(got) >= 2, plain(a)
    assert "вы просили без него" in plain(a) and "Стеклодекор" in plain(a)


def test_batch_only_for_one_payee(site):
    talk = site.talk("a")
    a = talk.send(f"{PAY['all']}, только стеклодекору")
    assert payees(site, talk, a) == {"cp_steklodekor"}, plain(a)


def test_batch_keeps_the_reserve_without_a_question(site):
    talk = site.talk("a")
    a = talk.send(f"{PAY['all']}, но оставь 2000")
    assert a["kind"] == "confirmation_required" and "cp_steklodekor" in payees(site, talk, a), plain(a)


@pytest.mark.parametrize("cond", ["но сначала самые срочные", "кроме Пупкинзона", "только половину"])
def test_batch_with_a_strange_condition_asks(site, cond):
    talk = site.talk("a")
    before = len(site.documents(talk))
    a = talk.send(f"{PAY['all']}, {cond}")
    assert a["kind"] == "clarification" and len(site.documents(talk)) == before, plain(a)
    assert len(payees(site, talk, talk.press("o1"))) >= 4

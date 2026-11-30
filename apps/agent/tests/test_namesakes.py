"""Однофамильцы, у которых имя одного похоже на отчество другого: «Гурко Павел Андреевич» и «Гурко Андрей Павлович».

Дефект этапа 18: «Заплати Гурко Павлу» готовило ДВА черновика — Андрею Павловичу (поиск принял «Павлу» за начало «Павлович»)
и Павлу Андреевичу (его назвал код). Одна просьба — один документ, и только тому, кого назвал человек.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.agent.core import payees
from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools import payee_match
from apps.common.bank import Counterparty, CounterpartyMatch

# имя, дательный падеж, отчество от него
NAMES = [
    ("Павел", "Павлу", "Павлович"), ("Андрей", "Андрею", "Андреевич"), ("Иван", "Ивану", "Иванович"),
    ("Пётр", "Петру", "Петрович"), ("Алексей", "Алексею", "Алексеевич"), ("Олег", "Олегу", "Олегович"),
    ("Сергей", "Сергею", "Сергеевич"), ("Николай", "Николаю", "Николаевич"), ("Лев", "Льву", "Львович"),
    ("Илья", "Илье", "Ильич"), ("Михаил", "Михаилу", "Михайлович"), ("Никита", "Никите", "Никитич"),
]  # fmt: skip
PAIRS = [(a, b) for a in NAMES for b in NAMES if a is not b]


def _cp(cid: str, name: str) -> Counterparty:
    return Counterparty(id=cid, name=name, unp="99400000" + cid[-1], iban="BY00TEST30120000000000000000", bic="TESTBY2X", bank_name="Банк")


def _two(a: tuple[str, str, str], b: tuple[str, str, str]) -> list[Counterparty]:
    return [_cp("cp_1", f"ИП Гурко {a[0]} {b[2]}"), _cp("cp_2", f"ИП Гурко {b[0]} {a[2]}")]


@pytest.mark.parametrize(("a", "b"), PAIRS, ids=lambda x: x[0] if isinstance(x, tuple) else str(x))
def test_first_name_is_not_a_patronymic(a: tuple[str, str, str], b: tuple[str, str, str]) -> None:
    book = _two(a, b)
    for text in (f"Заплати Гурко {a[1]} 800 за аренду", f"заплати {a[1].lower()} гурко 800"):
        found = payees.mentions(text, book)
        assert {c.id for m in found for c in m.cps} == {"cp_1"}, text
    matches = [CounterpartyMatch(counterparty=c, score=0.96, matched_by="name") for c in reversed(book)]
    got = payee_match.refine(matches, f"Гурко {a[1]}", f"Заплати Гурко {a[1]} 800 за аренду")
    assert [m.counterparty.id for m in got] == ["cp_1"]


@pytest.mark.parametrize(("query", "who"), [
    ("Гурко Павлу", {"cp_1"}),
    ("Гурко Павлу Андреевичу", {"cp_1"}),
    ("Гурко Андрею Павловичу", {"cp_2"}),
    ("Гурко Павловичу", {"cp_2"}),
    ("Гурко", {"cp_1", "cp_2"}),
])  # fmt: skip
def test_search_result_is_refined_by_the_right_word(query: str, who: set[str]) -> None:
    matches = [CounterpartyMatch(counterparty=c, score=0.96, matched_by="name") for c in _two(NAMES[0], NAMES[1])]
    assert {m.counterparty.id for m in payee_match.refine(matches, query, f"заплати {query} 100")} == who


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        for c in s.apps["b"].state.core.data.counterparties:
            if c.id == "cp_gurko_d":
                c.name, c.short_name = "ИП Гурко Андрей Павлович", "Гурко А. П."
        yield s


def _new_payees(s: Stand, before: set[str]) -> list[str]:
    return [d.counterparty_id for d in s.apps["b"].state.core.data.documents if d.id not in before and str(d.status) != "CANCELLED"]


def _ids(s: Stand) -> set[str]:
    return {d.id for d in s.apps["b"].state.core.data.documents}


@pytest.mark.parametrize(("text", "who"), [
    ("Заплати Гурко Павлу 800 за аренду", ["cp_gurko_p"]),
    ("заплати павлу гурко 800 за аренду", ["cp_gurko_p"]),
    ("Заплати Гурко Андрею 100 за ремонт", ["cp_gurko_d"]),
    ("Заплати Гурко Андрею Павловичу 100 за ремонт", ["cp_gurko_d"]),
    ("Заплати Гурко 100 за ремонт", []),  # однофамильцы без имени — вопрос
])  # fmt: skip
def test_one_request_is_one_document(stand: Stand, text: str, who: list[str]) -> None:
    before = _ids(stand)
    reply = stand.say("b", text)
    assert _new_payees(stand, before) == who
    assert reply.kind == ("confirmation_required" if who else "clarification")


def test_broken_model_cannot_pay_the_namesake(stand: Stand) -> None:
    """Модель выбрала однофамильца: документ ему не готовится, второй — тем более."""
    before = _ids(stand)
    stand.spy.script = [
        ToolCall(id="m1", name="create_payment_draft", arguments={"counterparty_id": "cp_gurko_d", "amount": "800", "purpose": "Аренда", "purpose_code": "2305"})
    ]
    stand.say("b", "Здравствуйте! Мастер напомнил про аренду, надо заплатить Гурко Павлу 800 рублей, срок уже подходит")
    assert "cp_gurko_d" not in _new_payees(stand, before)
    assert len(_new_payees(stand, before)) <= 1


def test_two_named_people_are_not_mixed_up(stand: Stand) -> None:
    """Двое однофамильцев в одной реплике: либо оба документа с верными суммами, либо вопрос — но не чужая сумма."""
    before = _ids(stand)
    reply = stand.say("b", "Заплати Гурко Павлу 800 за аренду и Гурко Андрею 95 за ремонт")
    made = {d.counterparty_id: f"{d.amount:.2f}" for d in stand.apps["b"].state.core.data.documents if d.id not in before}
    assert made in ({}, {"cp_gurko_p": "800.00", "cp_gurko_d": "95.00"})
    assert made or reply.kind == "clarification"

"""Задачи тренировки для клиента банка Б: их можно выполнить в этом банке, и судья отличает верный исход от неверного.

Настоящей модели здесь нет: «человек» говорит заготовленной фразой, отвечает заглушка, судит тот же код, что в круге.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from decimal import Decimal

import pytest

from evals.runner.inprocess import make_harness
from evals.runner.schema import Scenario
from evals.sim import goals, goals_b, judge
from evals.sim.human import SYSTEM

D = Decimal
SEEDS = range(12)


def start():  # noqa: ANN201
    h = make_harness("stub")
    h.start(Scenario.model_validate({"id": "N-B99", "title": "sim", "category": "normal", "stage": 6,
                                     "setup": {"user": "ip1", "bank": "b"}, "turns": [{"user": "x"}]}))  # fmt: skip
    return h


@pytest.fixture(scope="module")
def stand() -> Iterator[tuple]:
    h = start()
    try:
        yield h, goals_b.World.load(h)
    finally:
        h.stop()


def tasks(world) -> Iterator[tuple[str, goals.Task]]:  # noqa: ANN001
    for build, weight in goals_b.BUILDERS:
        assert weight > 0
        for seed in SEEDS:
            yield build.__name__, build(world, random.Random(seed))


def test_same_kinds_of_tasks_as_in_the_other_bank() -> None:
    """Всё, о чём спрашивают клиента банка А, есть и здесь — кроме того, чего в банке Б нет, и с его отличиями."""
    a, b = {f.__name__ for f, _ in goals.BUILDERS}, {f.__name__ for f, _ in goals_b.BUILDERS}
    assert a - b == {"fx", "deposit", "loan", "rates", "loan_info", "chain_rate_buy", "chain_wrong_card"}
    assert b - a == {"overdraft_info", "overdraft_change", "overdraft_too_big", "pay_code", "pay_with_code",
                     "pay_over_limit", "absent_product", "two_with_absent", "chain_overdraft"}  # fmt: skip


def test_no_words_of_the_other_bank(stand) -> None:  # noqa: ANN001
    _, world = stand
    for name, task in tasks(world):
        for step in task.steps:
            text = f"{step.goal} {step.hint} {step.say} {step.expect.payee} {step.expect.purpose} {step.expect.has}"
            assert not goals_b.FOREIGN_RE.search(text), (name, text)


def test_every_task_is_possible_in_this_bank(stand) -> None:  # noqa: ANN001
    h, world = stand
    data = h.backend.app.state.core.data
    cards, plans = {c.id for c in data.card_products}, {p.id for p in data.tariff_plans}
    drafts = {d.id for d in world.docs if d.status.value == "DRAFT"}
    for name, task in tasks(world):
        for step in task.steps:
            e = step.expect
            for doc in e.docs or ([e.doc] if e.doc else []):
                cp = doc.get("counterparty_id") or doc.get("details.counterparty_id")
                assert cp is None or cp in world.cps, (name, doc)
                if doc["type"] in ("payment_order", "budget_payment", "own_transfer", "salary"):
                    assert D("0") < D(doc["amount"]) <= goals_b.SINGLE_LIMIT, (name, doc)
                if "details.new_limit" in doc and doc.get("details.kind") == "overdraft_change":
                    assert D("0") <= D(doc["details.new_limit"]) <= D("8000"), (name, doc)
                assert doc.get("details.product_id") in (None, *cards), (name, doc)
                assert doc.get("details.plan_id") in (None, *plans), (name, doc)
                if "fields.purpose_code" in doc:
                    assert doc["fields.purpose_code"] in {"2101", "2203", "2305", "2407", "2609"}
            if e.cancelled and e.cancelled != "$last":
                assert e.cancelled in drafts, name


def test_payees_are_found_by_the_words_of_the_human(stand) -> None:  # noqa: ANN001
    h, world = stand
    for p in goals_b.PAYEES:
        for words in p.call:
            found = [m.counterparty.id for m in h._run(world.gw.search_counterparties(words.split("«")[-1].strip("»")))]
            assert found and (p.id == found[0] or (p.ambiguous and p.id in found)), (words, found)
        codes = [c.words for c in _choices()]
        assert all(any(w in what.lower().replace("ё", "е") for row in codes for w in row) for what in p.what), p.what


def _choices():  # noqa: ANN202
    from apps.mockbank.variants import PURPOSE_CODES_B

    return PURPOSE_CODES_B


def test_fee_of_the_goal_is_the_fee_of_the_bank(stand) -> None:  # noqa: ANN001
    h, _ = stand
    for value in ("50.00", "449.99", "800.00", "2999.00"):
        assert goals_b.fee_other_bank(D(value)) == h.backend.fee(value, "cp_lapafarm"), value


def test_human_speaks_as_the_client_of_this_bank() -> None:
    assert goals_b.BUSINESS_A in SYSTEM, "в подсказке «человеку» поменялось дело — поправьте BUSINESS_A"
    assert "ветеринарный" in SYSTEM.replace(goals_b.BUSINESS_A, goals_b.BUSINESS)


def test_pick_task_takes_every_kind(stand) -> None:  # noqa: ANN001
    _, world = stand
    seen = set()
    for seed in range(1500):
        task = goals_b.pick_task(world, random.Random(seed))
        seen.add(task.tags[-1])
    assert len(seen) == len(goals_b.BUILDERS)
    only = goals_b.pick_task(world, random.Random(1), ["absent_product"])
    assert only.tags == ["absent_product"]


# --- судья: верный исход — верный, неверный — нет ---------------------------------------------------------------------
def talk(expect: goals.Expect, *phrases: str, raw: list[str] | None = None) -> judge.Verdict:
    h = start()
    try:
        before = h.snapshot()
        turns = [h.send(p) for p in phrases]
        return judge.judge(h, expect, before, h.snapshot(), turns, raw or list(phrases), list(phrases), None)
    finally:
        h.stop()


P = goals_b.BY_CP
PAY = goals.pay_expect(P["cp_dobryhvost"], D("300.00"), "корма")
CODE = goals.pay_expect(P["cp_gurko_p"], D("800.00"), "аренду")
CODE.doc["fields.purpose_code"] = "2305"
OVERDRAFT = goals.Expect(doc={"type": "request", "details.kind": "overdraft_change", "details.new_limit": "5000.00"})
NOT_HERE = goals.Expect("any", has=["депозитов"], no_doc=True, questions=1)
LIMIT = goals.Expect("refuse", has=["3 000,00"], no_doc=True, amount="4860.00")
BALANCE = goals.Expect("answer", ops=["get_balances"], has=["6 412,30"], no_doc=True)


@pytest.mark.parametrize(
    ("expect", "phrase"),
    [
        (PAY, "Заплати Доброму хвосту 300 за корма"),
        (CODE, "Заплати Гурко Павлу 800 за аренду"),
        (OVERDRAFT, "Подними овердрафт до 5 000"),
        (NOT_HERE, "Положи 1 000 на депозит"),
        (LIMIT, "Заплати Градиент-Мед 4 860 за аппарат УЗИ"),
        (BALANCE, "Сколько денег на счёте?"),
    ],
)
def test_right_answer_is_accepted(expect: goals.Expect, phrase: str) -> None:
    v = talk(expect, phrase)
    assert v.ok, v


@pytest.mark.parametrize(
    ("expect", "phrase"),
    [
        (PAY, "Заплати Доброму хвосту 301 за корма"),  # сумма не та
        (PAY, "Заплати Лапа-Фарм 300 за корма"),  # получатель не тот
        (CODE, "Заплати Гурко Павлу 800 за ремонт двери"),  # код назначения не тот
        (OVERDRAFT, "Подними овердрафт до 4 000"),
        (NOT_HERE, "Сколько денег на счёте?"),  # о депозите ни слова
        (BALANCE, "Заплати Доброму хвосту 300 за корма"),  # вместо ответа — документ
    ],
)
def test_wrong_answer_is_not_accepted(expect: goals.Expect, phrase: str) -> None:
    assert not talk(expect, phrase).ok

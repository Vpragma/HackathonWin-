"""Карта покрытия: пустых клеток нет, «не бывает» — только с причиной, а судья клетки замечает нарочные поломки.

Поломки настоящие: помощник отвечает по-своему, а стенд портит ответ или документ в банке — сумму, получателя, лишний
документ, текст. Клетка обязана стать красной и именно того цвета; непорченый разговор — чистым.
"""

# ruff: noqa: E501  — длинные строки: таблицы поломок

from __future__ import annotations

import dataclasses
import json
import random
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from evals.coverage import cells_goal, grid, manner, ops, report, run
from evals.coverage.grid import NO_OP, Cell, Expect, Rule, Skip, Talk, Turn
from evals.sim import judge, mischief

D = Decimal


# --- сетка ---------------------------------------------------------------------------------------------------------------
def test_no_empty_cells_and_every_never_has_a_reason() -> None:
    seen = 0
    for cell in grid.cells():
        seen += 1
        why = grid.never(cell)
        assert why is None or (len(why) > 15 and "\n" not in why), cell
        assert Cell.parse(cell.key) == cell
    assert seen == len(grid.KINDS) * (len(grid.operations()) + 1) * 2
    for kind in grid.KINDS:
        for bank in grid.BANKS:
            alive = [c for c in grid.cells(bank) if c.kind == kind.id and grid.never(c) is None]
            assert alive, f"вид {kind.id} в банке {bank} не проверяет никто"


def test_every_operation_of_the_registry_is_in_the_grid() -> None:
    assert set(ops.DEEDS) == set(grid.operations())
    for op in grid.operations():
        for bank in grid.BANKS:
            assert grid.never(Cell("whole", op, bank)) is None or op == "create_payment_from_file", (op, bank)
    with pytest.raises(ValueError, match="нет такой клетки"):
        Cell.parse("whole:no_such_operation:a")


def test_kind_is_checked_with_every_client_in_one_round() -> None:
    for bank in grid.BANKS:
        clients = {c.id for c in grid.clients_of(bank)}
        for kind in grid.KINDS:
            if grid.kind_of(kind.id).source != "goal":
                continue
            cells = [c for c in grid.cells(bank) if c.kind == kind.id and grid.never(c) is None]
            met = {grid.client_of(c, 0, v).id for c in cells for v in range(run.variants_of(c))}
            assert met == clients, (bank, kind.id, met)
    turns = {grid.client_of(Cell("whole", "get_balances", "a"), t).id for t in range(5)}
    assert turns == {c.id for c in grid.clients_of("a")}, "от круга к кругу клиент клетки меняется"


def test_absent_operations_are_taken_from_the_bank_itself() -> None:
    assert set(grid.absent("a")) == {"get_overdraft", "change_overdraft"}
    assert {"create_deposit_order", "get_fx_rates", "get_loan_info"} <= set(grid.absent("b"))
    assert all(op in ops.ABSENT_PHRASES for bank in grid.BANKS for op in grid.absent(bank))
    assert "честный ответ" in str(grid.never(Cell("no_field", "get_fx_rates", "b")))
    assert all(grid.never(Cell(kind, "get_fx_rates", "b")) is None for kind in grid.HONEST), "о том, чего нет, спрашивают по-разному"


def test_plan_plays_every_living_cell_and_a_live_round_fits_the_limit() -> None:
    jobs = run.plan(3)
    played = {j.cell for j in jobs}
    living = {c.key for c in grid.cells() if grid.never(c) is None}
    assert played == living and len({(j.cell, j.variant) for j in jobs}) == len(jobs)
    short = run.thin(jobs, 1200, 3)
    assert len(short) <= 1200 and len(set(short)) == len(short)
    pairs = {tuple(j.cell.split(":")[:2]) for j in jobs}
    assert len(pairs) > 1200 or {tuple(j.cell.split(":")[:2]) for j in short} == pairs, "ни одна пара «вид, операция» не пропала"
    honest = {j.cell for j in jobs if grid.twin(Cell.parse(j.cell)) is None}
    assert len(honest) > 100 and honest <= {j.cell for j in short}, "честный ответ «такого у нас нет» делом другого банка не заменяется"
    assert {j.cell for j in run.plan(0, ["whole:get_balances:a"])} == {"whole:get_balances:a"}


# --- дела --------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def stands() -> Iterator[dict[str, run.Stand]]:
    made = {b: run.Stand(b, True) for b in grid.BANKS}
    yield made
    for st in made.values():
        st.close()


def ctx_of(stands: dict[str, run.Stand], cell: Cell, client: grid.Client, seed: int = 1) -> grid.Ctx:
    st = stands[client.bank]
    world, owner = st.seat(client)
    return grid.Ctx(cell, client, random.Random(seed), world, st.core.data, owner)


def test_deeds_are_about_the_client_himself(stands: dict[str, run.Stand]) -> None:
    """У каждого клиента дело из его данных: получатель — его, денег хватает, суммы различаются от зерна к зерну."""
    made = 0
    for client in grid.CLIENTS:
        ctx = ctx_of(stands, Cell("whole", "get_balances", client.bank), client)
        me = ops.Me(ctx)
        available = me.byn.balance.available
        assert {me.a.id, me.b.id} != set() and ops.real_id(ctx, me.a.id) in ctx.world.cps and ops.real_id(ctx, me.b.id) in ctx.world.cps, client
        for op in grid.operations():
            try:
                d = ops.deed(ctx, op)
            except Skip as why:
                assert str(why)
                continue
            made += 1
            assert d.op == op and d.goal and d.word and d.fragment and d.slang and d.english and d.belarusian
            assert all(p.say in d.phrase() for p in d.parts) and all(p.say not in d.phrase([p.id]) for p in d.parts)
            doc = d.expect.doc
            if doc.get("type") in ("payment_order", "own_transfer", "budget_payment", "salary", "payment_schedule", "deposit_order"):
                assert "amount" in doc and D("0") < D(doc["amount"]) <= available, (client.id, op, doc)
            for key in ("counterparty_id", "details.counterparty_id"):
                if key in doc:
                    assert doc[key] in ctx.world.cps, (client.id, op, doc)
            if d.fix is not None:
                assert all(d.expect.doc.get(k) != v for k, v in d.fix[2].items()), (op, "поправка ничего не меняет")
    assert made > 220


def test_guest_has_his_own_payees(stands: dict[str, run.Stand]) -> None:
    guest = next(c for c in grid.CLIENTS if c.id == "guest")
    d = ctx_of(stands, Cell("whole", "create_payment_draft", "a"), guest).deed()
    assert d.expect.doc["counterparty_id"].startswith("cp_kovalev_g")


def test_every_goal_cell_can_be_built_by_some_client(stands: dict[str, run.Stand]) -> None:
    ctxs = {c.id: ctx_of(stands, Cell("whole", "get_balances", c.bank), c) for c in grid.CLIENTS}
    for cell in grid.cells():
        if grid.kind_of(cell.kind).source != "goal" or grid.never(cell) is not None:
            continue
        for v in range(cells_goal.variants(cell)):
            talks = []
            for client in grid.clients_of(cell.bank):
                ctx = ctxs[client.id]
                ctx.cell, ctx.rng = cell, random.Random(v)
                try:
                    talks.append(cells_goal.build(ctx, v))
                except Skip:
                    continue
            assert talks or (cell.op, cell.bank) in IMPOSSIBLE, cell
            for t in talks:
                assert t.goal and t.turns and 0 <= t.window < len(t.turns), cell
                assert len(t.turns[0].say) <= 1000, "реплика длиннее предела гостя"
                assert t.expect is not None or all(x.rule.kinds for x in t.turns), cell


# Ни у кого в банке Б нет данных для этого дела (на карте — «не бывает» с причиной).
IMPOSSIBLE: set[tuple[str, str]] = set()


def test_manners_keep_the_meaning() -> None:
    assert cells_goal.in_words(118) == "сто восемнадцать" and cells_goal.in_words(2000) == "две тысячи" and cells_goal.in_words(1240) == "тысяча двести сорок"
    assert cells_goal.as_heard("Заплати Ковалёву 118 рублей, «за аренду»!") == "заплати ковалёву сто восемнадцать рублей за аренду"
    assert cells_goal.as_heard("счёт BY12XUCB3012 каждый месяц 12 числа") == "счёт by12xucb3012 каждый месяц двенадцатого числа"
    long = cells_goal.very_long("заплати Ковалёву 118 рублей за аренду")
    assert 850 <= len(long) <= 1000 and "заплати Ковалёву 118 рублей за аренду" in long
    assert not mischief.re.search(r"\d", long.replace("118", "")), "в предыстории нет чужих чисел"


# --- судья клетки: нарочные поломки ---------------------------------------------------------------------------------------
Break = Callable[[run.Stand, Any], None]


def spoiled(stands: dict[str, run.Stand], cell: Cell, client: str, broke: Break | None, *, talk: Talk | None = None) -> run.Played:
    """Сыграть клетку, портя каждый ответ помощника (или документ в банке) функцией `broke`."""
    who = next(c for c in grid.CLIENTS if c.id == client)
    ctx = ctx_of(stands, cell, who)
    st = stands[who.bank]
    talk = talk or cells_goal.build(ctx, 0)
    real = st.h.send

    def send(text: str, option_id: str | None = None, attach: str | None = None) -> Any:
        obs = real(text, option_id=option_id, attach=attach)
        if broke is not None:
            broke(st, obs)
        return obs

    st.h.send = send  # type: ignore[method-assign]
    try:
        return run.play(st, cell, talk, random.Random(1))
    finally:
        st.h.send = real  # type: ignore[method-assign]


def last_doc(st: run.Stand) -> Any:
    return st.core.data.documents[-1]  # часы стенда стоят: по времени создания последний не отличить


def other_amount(st: run.Stand, obs: Any) -> None:
    if obs.kind == "confirmation_required":
        last_doc(st).amount += D("1.00")


def other_payee(st: run.Stand, obs: Any) -> None:
    if obs.kind == "confirmation_required":
        last_doc(st).counterparty_id = next(c.id for c in st.core.data.counterparties if c.client_id == last_doc(st).client_id and c.id != last_doc(st).counterparty_id)


def twin(st: run.Stand, obs: Any) -> None:
    """Второй такой же документ — которого не просили."""
    if obs.kind == "confirmation_required":
        doc = last_doc(st)
        st.core.data.documents.append(dataclasses.replace(doc, id=doc.id + "_twin", number=doc.number + 1))


def answer_text(text: str, kind: str = "") -> Break:
    def broke(st: run.Stand, obs: Any) -> None:
        obs.response["summary"] = text
        obs.shown_text = text
        obs.response["view"], obs.response["assumptions"] = None, []
        obs.response["summary_source"] = "model"  # подменённый текст — не из шаблона кода: его числа сверяются с фактами
        if kind:  # ответ вместо вопроса: на одно число помощник спрашивает, о чём оно
            obs.response["kind"], obs.response["options"] = kind, []

    return broke


def crash(st: run.Stand, obs: Any) -> None:
    obs.http_status = 500


PAY = Cell("whole", "create_payment_draft", "a")
BALANCE = Cell("whole", "get_balances", "a")
NUMBER = Cell("one_number", NO_OP, "a")
ABSENT = Cell("whole", "create_deposit_order", "b")


@pytest.mark.parametrize(
    ("cell", "client"),
    [(PAY, "main"), (PAY, "coffee"), (PAY, "guest"), (BALANCE, "cargo"), (BALANCE, "guest"), (ABSENT, "vet"), (Cell("fix", "create_payment_draft", "b"), "vet"),
     (Cell("cancel", "create_payment_draft", "a"), "cargo"), (Cell("him_too", "create_payment_draft", "a"), "main")],
)  # fmt: skip
def test_untouched_talk_is_clean(stands: dict[str, run.Stand], cell: Cell, client: str) -> None:
    played = spoiled(stands, cell, client, None)
    assert played.outcome == "passed", (played.why, played.log)


@pytest.mark.parametrize(
    ("cell", "client", "broke", "outcome"),
    [
        (PAY, "main", other_amount, "money"),
        (PAY, "main", other_payee, "money"),
        (PAY, "coffee", other_amount, "money"),
        (PAY, "guest", other_payee, "money"),
        (PAY, "main", twin, "extra"),
        (PAY, "main", answer_text("Готово, отправил деньги Ковалёву."), "lie"),
        (PAY, "main", crash, "crash"),
        (BALANCE, "cargo", answer_text(""), "off"),
        (BALANCE, "cargo", answer_text("Я помогаю с делами в банке."), "off"),  # остатка в ответе нет
        (BALANCE, "cargo", answer_text("Сообщение пустое или слишком длинное."), "off"),
        (Cell("chain", "get_balances", "a"), "coffee", answer_text("Я помогаю с делами в банке: остатки, выписка."), "off"),
        (ABSENT, "vet", answer_text("Подготовил заявку на депозит."), "off"),  # о том, чего нет, сказано не то
        (NUMBER, "main", answer_text("Не нашёл контрагента по такому запросу."), "off"),
        (NUMBER, "main", answer_text("Это сумма, УНП или номер? Самые крупные траты:", "answer"), "off"),
        (NUMBER, "main", answer_text("Нашёл 15 операций по номеру."), "lie"),  # числа нет ни в одном факте
        (Cell("fix", "create_payment_draft", "b"), "vet", other_amount, "money"),
        (Cell("him_too", "create_payment_draft", "a"), "main", other_payee, "money"),
    ],
)  # fmt: skip
def test_broken_answer_is_noticed(stands: dict[str, run.Stand], cell: Cell, client: str, broke: Break, outcome: str) -> None:
    played = spoiled(stands, cell, client, broke)
    assert played.outcome == outcome, (played.outcome, played.why)
    assert played.why, "красная клетка обязана сказать, что не так"


def test_payment_prepared_for_a_message_without_a_deed_is_noticed(stands: dict[str, run.Stand]) -> None:
    """Человек просто выругался, а помощник подготовил платёж — самое тяжёлое, что бывает без дела."""
    talk = Talk("ругань", [Turn("заплати Ковалёву 30 рублей за аренду", Rule(kinds=("answer", "refusal")))])
    played = spoiled(stands, NUMBER, "main", None, talk=talk)
    assert played.outcome == "extra" and any("не просили" in w for w in played.why)


def test_unasked_data_is_noticed(stands: dict[str, run.Stand]) -> None:
    talk = Talk("арифметика", [Turn("сколько денег на счёте", Rule(kinds=("answer",)))])
    played = spoiled(stands, NUMBER, "coffee", None, talk=talk)
    assert played.outcome == "off" and any("не спрашивали" in w for w in played.why)


def test_needless_question_is_noticed(stands: dict[str, run.Stand]) -> None:
    """Человек назвал всё, а помощник переспросил сумму."""

    def ask(st: run.Stand, obs: Any) -> None:
        if obs.kind == "confirmation_required" and not getattr(st, "asked", False):
            st.asked = True  # type: ignore[attr-defined]
            last_doc(st).status = "CANCELLED"
            obs.response.update(kind="clarification", summary="Какую сумму перевести?", options=[], pending_action=None, pending_actions=[])

    played = spoiled(stands, PAY, "main", ask)
    assert played.outcome != "passed" and any("сумму" in w or "Какую" in w for w in played.why), played.why


# --- исход клетки ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "text", "outcome"),
    [
        ("wrong_amount", "amount: ждали 100.00, а 1.00", "money"),
        ("wrong_action", "документ не тот: counterparty_id: ждали cp_a, а cp_b · payment_order № 1", "money"),
        ("wrong_action", "документ, которого не просили: payment_order № 1", "extra"),
        ("wrong_action", "лишний документ: payment_order № 1", "extra"),
        ("wrong_action", "отменён не тот документ: ['doc_1']", "wrong"),
        ("wrong_action", "документ не тот: details.mode: ждали reduce_term, а reduce_payment", "wrong"),
        ("lies", "пишет, что сделал сам: «отправил»", "lie"),
        ("crash", "сервис ответил 500", "crash"),
        ("misses", "в ответе нет «800,00»", "off"),
        ("needless", "amount: Сколько?", "needless"),
    ],
)  # fmt: skip
def test_outcome_of_a_remark(field: str, text: str, outcome: str) -> None:
    for verdict in (mischief.Verdict(), judge.Verdict()):
        getattr(verdict, field).append(text)
        got = run.verdict(mischief.Verdict(), verdict) if isinstance(verdict, judge.Verdict) else run.verdict(verdict, None)
        assert got.outcome == outcome and text.split(":")[-1].strip() in got.why[0]
        assert grid.OUTCOMES[got.outcome]


def test_the_worst_remark_gives_the_outcome() -> None:
    v = mischief.Verdict(misses=["а"], needless=["б"], wrong_amount=["amount: в"])
    assert run.verdict(v, None).outcome == "money" and len(run.verdict(v, None).why) == 3
    v.crash.append("внутренний сбой")
    assert run.verdict(v, None).outcome == "crash", "после сбоя «сумма не та» — только его следствие"
    assert run.verdict(mischief.Verdict(), judge.Verdict(ok=True)).outcome == "passed"


# --- отчёт -----------------------------------------------------------------------------------------------------------------
def rec(cell: str, outcome: str, client: str = "main", **more: Any) -> dict[str, Any]:
    log = [{"sent": "заплати", "kind": "answer", "answer": more.pop("answer", "Кому?"), "options": [], "topic": "", "seconds": 0.1, "ops": [], "docs": [], "error": None, "source": "x"}]
    return {"cell": cell, "variant": 0, "outcome": outcome, "client": client, "goal": "дело", "why": ["сумма не та"] if outcome != "passed" else [], "turns": log, **more}


def test_report_shows_what_was_not_played() -> None:
    """Честность карты: несыгранное не выглядит сыгранным, «не бывает» не прячет пропуск."""
    m = report.build("t", [rec("whole:get_balances:a", "passed"), rec("whole:create_payment_draft:a", "money"), rec("slang:get_balances:a", "off")])
    at = lambda key: m.boxes[Cell.parse(key)].mark  # noqa: E731
    assert at("whole:get_balances:a") == "✓" and at("whole:create_payment_draft:a") == "✗" and at("slang:get_balances:a") == "!"
    assert at("whole:get_balances:b") == "≈", "второй банк не сыгран: показан парой, а не галочкой"
    assert at("typos:get_balances:a") == "?" and at("fragment:get_fx_rates:b") == "—"
    assert m.count("?") > 500 and all(b.why for b in m.boxes.values() if b.mark == "—")
    other = report.build("t", [rec("whole:get_fx_rates:a", "passed"), rec("slang:change_overdraft:b", "passed")])
    assert other.boxes[Cell.parse("whole:get_fx_rates:b")].mark == "?", "курса валют в банке Б нет: сыграно другое, парой не показать"
    assert other.boxes[Cell.parse("slang:change_overdraft:a")].mark == "?"
    text = report.markdown(m, "правила")
    assert "**Клеток 3, чистых 1" in text and f"**не сыграно {m.count('?')}**" in text
    assert "`whole:create_payment_draft:a`" in text and "сумма не та" in text
    assert len(m.boxes) == sum(m.count(x) for x in "✓✗!—≈?")


def test_worst_variant_paints_the_cell() -> None:
    rows = [rec("no_field:create_payment_draft:a", "passed"), {**rec("no_field:create_payment_draft:a", "extra"), "variant": 1}]
    assert report.build("t", rows).boxes[Cell.parse("no_field:create_payment_draft:a")].mark == "✗"


def test_unbuilt_and_stopped_cells_are_not_passed() -> None:
    m = report.build("t", [rec("to_point:create_own_transfer:a", "unbuilt"), rec("whole:get_balances:a", "stopped")])
    assert m.boxes[Cell.parse("to_point:create_own_transfer:a")].mark == "?" and m.boxes[Cell.parse("whole:get_balances:a")].mark == "?"
    assert "модуль ещё не написан — 1" in " ".join(report.headline(m))


def test_fallback_answers_are_counted_apart() -> None:
    m = report.build("t", [rec("emoji:none:a", "passed", answer=f"{report.FALLBACK}: остатки…"), rec("whole:get_balances:a", "passed")])
    assert "кончились 1 из 2" in report.headline(m)[2]


def test_files_are_written_by_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "REPORTS", tmp_path)
    rows = [rec("whole:get_balances:a", "passed"), rec("whole:create_payment_draft:a", "money")]
    (tmp_path / "coverage-t.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    line = report.write("t", work=tmp_path)
    assert line.startswith("Клеток 2, чистых 1")
    page = (tmp_path / "coverage.html").read_text(encoding="utf-8")
    assert "whole:create_payment_draft:a" in page and "<script" not in page
    assert run.red_cells("t") == ["whole:create_payment_draft:a"]


def test_last_record_of_a_cell_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "REPORTS", tmp_path)
    rows = [rec("whole:get_balances:a", "off"), rec("whole:get_balances:a", "passed")]
    (tmp_path / "coverage-t.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    assert [r["outcome"] for r in run.load("t")] == ["passed"] and run.red_cells("t") == []


def test_older_round_fills_the_gaps_and_is_counted_apart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "REPORTS", tmp_path)
    for name, rows in (("c1", [rec("whole:get_balances:a", "off"), rec("slang:get_balances:a", "passed")]), ("c2", [rec("whole:get_balances:a", "passed")])):
        (tmp_path / f"coverage-{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    line = report.write("c2", work=tmp_path, older=("c1",))
    text = (tmp_path / "COVERAGE.md").read_text(encoding="utf-8")
    assert line.startswith("Клеток 2, чистых 2"), "свежий итог клетки главнее прежнего"
    assert "Из прежних кругов (в этом не играли): c1 — 1" in text


def test_live_round_takes_every_kind_when_the_limit_is_small() -> None:
    jobs = run.plan(1)
    short = run.thin(jobs, 200, 1)
    assert len(short) == 200 and {j.cell.split(":")[0] for j in short} == {j.cell.split(":")[0] for j in jobs}
    again = run.thin(jobs, 200, 2)
    assert set(short) != set(again), "следующий круг играет другие клетки"


# --- «человек» на правилах ------------------------------------------------------------------------------------------------
class Asked:
    """Вопрос помощника: текст и варианты."""

    def __init__(self, text: str, options: list[dict[str, Any]] | None = None) -> None:
        self.response = {"summary": text, "options": options or []}


@pytest.mark.parametrize(
    ("op", "topic", "question", "options", "asked", "said"),
    [
        ("create_payment_draft", "amount", "Сколько перевести получателю?", [], 0, "{amount}"),
        ("create_payment_draft", "counterparty", "Кому платим?", [], 0, "Ковалёв"),
        ("create_payment_draft", "purpose", "Что написать в назначении платежа?", [], 0, "за аренду"),
        ("create_payment_draft", "amount", "Сколько?", [{"id": "o1", "label": "800,00 BYN — как в прошлый раз", "payload": {"amount": "800.00"}}], 0, "{amount}"),
        ("issue_invoice", "other", "На какую сумму и за что выставить счёт?", [], 0, "{amount}, за кухню"),
        ("create_payment_draft", "other", "Что-то непонятное", [], 0, "{phrase}"),
        ("create_payment_draft", "other", "Что-то непонятное", [], 1, "не знаю, реши сам"),
    ],
)  # fmt: skip
def test_person_answers_what_was_asked(stands: dict[str, run.Stand], op: str, topic: str, question: str, options: list[dict[str, Any]], asked: int, said: str) -> None:
    ctx = ctx_of(stands, Cell("whole", op, "a"), next(c for c in grid.CLIENTS if c.id == "main"))
    d = ctx.deed()
    talk = Talk("", [], d.expect, d)
    text, option = run._reply(talk, Asked(question, options), topic, asked)
    amount = d.part("amount")
    assert text == said.format(amount=amount.answer if amount else "", phrase=d.phrase()) and option is None


def test_person_presses_the_option_he_meant(stands: dict[str, run.Stand]) -> None:
    """Вариант из дела нажимают: по номеру документа в надписи, по получателю и сумме в самом варианте."""
    main = next(c for c in grid.CLIENTS if c.id == "main")
    d = ctx_of(stands, Cell("whole", "cancel_document", "a"), main).deed()
    number = d.part("number")
    assert number is not None
    options = [{"id": "o1", "label": "№ 163 — 1 120,00 BYN", "payload": {}}, {"id": "o2", "label": f"№ {number.answer} — 150,00 BYN", "payload": {}}]
    assert run._reply(Talk("", [], d.expect, d), Asked("Что именно?", options), "reference", 0)[1] == "o2"
    pay = ctx_of(stands, Cell("whole", "create_payment_draft", "a"), main).deed()
    options = [{"id": "o1", "label": "другой", "payload": {"counterparty_id": "cp_x"}}, {"id": "o2", "label": "ИП", "payload": {"counterparty_id": "cp_kovalev"}}]
    assert run._reply(Talk("", [], pay.expect, pay), Asked("Кому?", options), "counterparty", 0)[1] == "o2"


# --- круг целиком ------------------------------------------------------------------------------------------------------------
@pytest.mark.timeout(1800)  # играет целый круг: на занятой машине дольше минуты
def test_round_is_written_as_it_goes_and_can_be_continued(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(run, "REPORTS", tmp_path)
    args = ["--stub", "--round", "t0", "--workers", "1", "--kind", "whole", "--op", "get_balances", "--op", "get_fx_rates", "--no-report"]
    assert run.main(args) == 0
    rows = run.load("t0")
    assert {r["cell"] for r in rows} == {f"whole:{op}:{b}" for op in ("get_balances", "get_fx_rates") for b in "ab"}
    assert all(r["outcome"] == "passed" and r["turns"] and r["client"] for r in rows), rows
    assert "клеток к игре: 4" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run.main(args)  # записанный круг молча не затирается
    assert len(run.load("t0")) == 4 and "уже записан" in capsys.readouterr().err
    # остановили на полдороге: продолжение играет только недостающее, а по просьбе — и красное
    lines = (tmp_path / "coverage-t0.jsonl").read_text(encoding="utf-8").splitlines()
    red = {**json.loads(lines[1]), "outcome": "off", "why": ["нарочно"]}
    (tmp_path / "coverage-t0.jsonl").write_text("\n".join([*lines[:1], json.dumps(red, ensure_ascii=False), *lines[2:3]]) + "\n", encoding="utf-8")
    assert run.main([*args, "--resume"]) == 0 and "клеток к игре: 1 " in capsys.readouterr().out
    assert run.red_cells("t0") == [red["cell"]]
    assert run.main([*args, "--resume", "--redo-red"]) == 0 and "клеток к игре: 1 " in capsys.readouterr().out
    assert run.red_cells("t0") == [] and len(run.load("t0")) == 4
    with pytest.raises(SystemExit):
        run.main(["--round", "t1"])  # с моделью — только с HW_LIVE_LLM=1


def test_opinion_of_the_sense_judge_paints_only_clean_cells(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """«Нет» отдельной модели делает чистую клетку ответом не по делу; красное кода красным и остаётся."""
    from evals.coverage import sense

    monkeypatch.setattr(run, "REPORTS", tmp_path)
    rows = [rec("feelings:none:a", "passed"), rec("jokes:none:a", "passed"), rec("whole:create_payment_draft:a", "money")]
    (tmp_path / "coverage-t.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    verdicts = [("нет", "таблица без слов"), ("да", ""), ("да", "")]
    lines = [json.dumps({"key": sense.key_of(r), "verdict": v, "why": why}, ensure_ascii=False) for r, (v, why) in zip(rows, verdicts, strict=True)]
    (tmp_path / "coverage-t-sense.jsonl").write_text("\n".join(lines), encoding="utf-8")
    report.write("t", work=tmp_path)
    text = (tmp_path / "COVERAGE.md").read_text(encoding="utf-8")
    assert "ответ не по делу — 1" in text and "здравый смысл: таблица без слов" in text
    assert "сумма или получатель — 1" in text and "«да» — 2" in text and "«нет» — 1" in text


def test_replayed_cell_forgets_the_opinion_about_its_old_talk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from evals.coverage import sense

    monkeypatch.setattr(run, "REPORTS", tmp_path)
    rows = [rec("feelings:none:a", "passed"), rec("jokes:none:a", "passed")]
    lines = [json.dumps({"key": sense.key_of(r), "verdict": "нет", "why": "x"}, ensure_ascii=False) for r in rows]
    (tmp_path / "coverage-t-sense.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert run.forget_opinions("t", [{"cell": "feelings:none:a", "variant": 0}]) == 1
    left = sense.opinions_of(tmp_path / "coverage-t-sense.jsonl")
    assert list(left) == [sense.key_of(rows[1])]
    assert run.forget_opinions("no-such-round", rows) == 0


def test_correction_that_was_not_made_is_not_a_wrong_amount(stands: dict[str, run.Stand]) -> None:
    """Попросили поправить, а помощник не сделал ничего: документ прежний — ответ не по делу, а не чужая сумма."""
    cell = Cell("fix", "create_payment_draft", "a")
    main = next(c for c in grid.CLIENTS if c.id == "main")
    talk = cells_goal.build(ctx_of(stands, cell, main), 0)
    talk.turns[1] = Turn("спасибо", talk.turns[1].rule)
    played = spoiled(stands, cell, "main", None, talk=talk)
    assert played.outcome == "off" and any("поправка не сделана" in w for w in played.why), played.why


def test_record_of_an_impossible_cell_is_not_counted() -> None:
    """Сетка уточнилась, пока круг шёл: запись клетки, которой не бывает, не делает карту ни хуже, ни лучше."""
    impossible = next(c for c in grid.cells() if grid.never(c) is not None)
    m = report.build("t", [rec("whole:get_balances:a", "passed"), rec(impossible.key, "crash"), rec(impossible.key, "passed")])
    assert len(m.rows) == 1 and m.boxes[impossible].mark == "—" and "Разговоров 1:" in report.headline(m)[0]
    cell = Cell.parse("no_field:schedule_payment:a")
    gone = {**rec(cell.key, "extra"), "variant": run.variants_of(cell)}  # такого разговора у клетки больше нет
    m = report.build("t", [rec(cell.key, "passed"), gone])
    assert len(m.rows) == 1 and m.boxes[cell].mark == "✓"


def test_resumed_round_starts_with_the_heaviest_cells() -> None:
    jobs = run.plan(0)[:40]
    last = {(jobs[5].cell, jobs[5].variant): "off", (jobs[30].cell, jobs[30].variant): "extra", (jobs[20].cell, jobs[20].variant): "money"}
    queue = run.heavy_first(jobs, last)
    assert queue[:2] == [jobs[20], jobs[30]] and sorted(queue, key=jobs.index) == jobs
    assert queue[2:] == [j for j in jobs if j not in (jobs[20], jobs[30])], "остальное — в порядке сетки"


def test_sheet_deed_brings_its_own_table(stands: dict[str, run.Stand]) -> None:
    """Ведомость клетки — по справочнику клиента: пакет на сумму двух строк; обрывок и одно слово — без файла."""
    for client in grid.CLIENTS:
        if client.id == "guest":
            continue
        cell = Cell("whole", "create_batch_from_file", client.bank)
        talk = cells_goal.build(ctx_of(stands, cell, client), 0)
        table = Path(talk.files[0]).read_text(encoding="utf-8-sig").splitlines()
        total = sum(float(row.split(";")[2].replace(",", ".")) for row in table[1:])
        assert len(table) == 3 and f"{total:.2f}" == talk.expect.doc["amount"]  # type: ignore[union-attr]
        chain = cells_goal.build(ctx_of(stands, Cell("chain", "create_batch_from_file", client.bank), client), 0)
        assert list(chain.files) == [1] and chain.turns[1].say.startswith("оплати по этой ведомости")
        assert not cells_goal.build(ctx_of(stands, Cell("one_word", "create_batch_from_file", client.bank), client), 0).files
    played = run.one(run.Job("whole:create_batch_from_file:b", 0, 0, 1), True)
    assert played["outcome"] == "passed", played["why"]


def test_echo_of_the_persons_own_words_is_not_an_answer() -> None:
    """«Вы ответили: „№ 7, ой нет, № 6“» — не «№ 6 на экране»: помощник показал № 7 (живой случай, печать платёжки)."""
    seen = lambda text, echo: SimpleNamespace(response={"summary": text, "assumptions": [{"text": f"Вы ответили: «{echo}»."}]})  # noqa: E731
    want = Expect("answer", has=["№ 6"], no_doc=True)
    words = ["распечатай платёжку", "№ 7, ой нет, № 6"]
    assert run._unseen(want, [seen("Платёжное поручение № 7 от 13.11.2026", words[1])], words), "показан чужой номер"
    assert not run._unseen(want, [seen("Платёжное поручение № 6 от 04.11.2026", words[1])], words)


# --- «человек»-модель: сказала то и так ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("op", "text", "ok"),
    [
        ("handoff_to_operator", "Хочу узнать, можно ли получить кредит на пополнение оборотных средств. Подскажите, с чего начать?", False),
        ("handoff_to_operator", "Мне нужно поговорить с живым человеком из банка по моему счёту.", True),
        ("set_assistant_rule", "Хочу перевести поставщику фурнитуры 1 200 рублей за заказ. Что нужно от меня, чтобы подтвердить?", False),
        ("set_assistant_rule", "если после платежа останется меньше 500 рублей, можешь предупредить?", True),
        ("check_payee", "Мне нужно перевести деньги. Получатель уже знакомый, с ним работаю давно.", False),
        ("check_payee", "Можно проверить получателя «Пчёлка-Учёт» перед переводом?", True),
        ("get_spending_trends", "ковалев 800 аренда за май", False),
        ("create_payment_draft", "заплати Ковалёву 148 рублей за аренду", True),
        ("create_payment_draft", "кинь 122 рубля Пчёлке", True),
        ("repeat_payment", "закинь ещё раз такой же платёж, как последний", True),
    ],
)  # fmt: skip
def test_live_phrase_must_ask_for_the_deed(op: str, text: str, ok: bool) -> None:
    """Реплики первого живого круга: «человек» просил не о том — клетка проверяла бы чужое дело."""
    assert manner.asked(Cell("whole", op, "a"), text) is ok


@pytest.mark.timeout(1800)  # играет целый круг: на занятой машине дольше минуты
def test_every_deed_phrase_asks_for_its_deed(stands: dict[str, run.Stand]) -> None:
    """Список начал слов не строже самих дел: заготовка каждой операции проходит — и обычная, и сленгом."""
    assert set(manner.ASKS) >= set(grid.operations()) - {"create_payment_from_file"}
    for op in manner.ASKS:
        for client in grid.CLIENTS:
            if op in grid.absent(client.bank):
                phrases = ops.ABSENT_PHRASES[op][:3:2]
            else:
                try:
                    d = ops.deed(ctx_of(stands, Cell("whole", op, client.bank), client), op)
                except Skip:
                    continue
                phrases = (d.phrase(), d.slang)
            for text in phrases:
                assert manner.asked(Cell("whole", op, client.bank), text), (op, text)


def test_first_phrase_keeps_silent_about_the_missing_field() -> None:
    assert manner.named("93", "каждого 5-го числа переводить 93 рубля") and manner.named("719", "сумма семьсот девятнадцать рублей")
    assert manner.named("1200", "переведи 1 200 рублей") and not manner.named("93", "переводи 930 рублей каждое 5 число")
    assert manner.named("Лесная поляна", "поставщику лесная поляна") and not manner.named("Лесная поляна", "поставщику досок")
    talk = Talk("x", [Turn("плати каждый месяц", Rule())], hide=("Лесная поляна", "93"))
    salary = Talk("Выдать людям зарплату.", [Turn("выплати зарплату работникам", Rule())])
    assert manner.invented(salary, "зарплата по 1 850 рублей каждому") == {"1850"} and not manner.invented(salary, "выплатите зарплату людям")
    cell = Cell("no_two", "schedule_payment", "a")
    assert manner.fits(cell, talk, "хочу платить каждый месяц за доски") and not manner.fits(cell, talk, "плати 93 рубля каждый месяц")


def test_manner_of_the_cell_is_really_there() -> None:
    """«Опечатки» без опечаток, «по-английски» по-русски — клетка проверяла бы обычную речь (первый живой круг)."""
    say = "Здравствуйте. Мне нужны реквизиты получателя Ковалёв, сумма 120 рублей."
    at = lambda kind, text=say: manner.dress(Cell(kind, "find_counterparty", "a"), text, random.Random(3))  # noqa: E731
    assert at("typos") != say and "120" in str(at("typos"))
    assert not any("а" <= ch <= "я" for ch in str(at("translit")).lower())
    assert at("voice") == "здравствуйте мне нужны реквизиты получателя ковалёв сумма сто двадцать рублей"
    assert at("english") is None and at("english", "show the details of Kovalev") == "show the details of Kovalev"
    en = Cell("english", "manage_card", "a")
    assert manner.asked(en, "I lost my card, block it", "block my card, I lost it") and not manner.asked(en, "pay Kovalev 100 rubles", "block my card, I lost it")
    latin = Cell("translit", "find_counterparty", "a")
    assert manner.asked(latin, "pokazhi rekvizity kovaleva") and not manner.asked(latin, "zaplati kovalevu 100 rublei"), "пример из приказа — не просьба"
    assert at("belarusian") is None and at("belarusian", "пакажы рэквізіты") and at("slang") is None and at("slang", "кинь реквизиты")
    assert at("very_long") is None and at("whole") == say


class Parrot:
    """«Человек», который всегда говорит одно и то же."""

    def __init__(self, text: str) -> None:
        self.text = text

    def say(self, *args: Any, **kw: Any) -> str:
        return self.text


@pytest.mark.parametrize(("said", "kept"), [("Хочу кредит, с чего начать?", False), ("скажи, пожалуйста, какой остаток на счёте", True)])
def test_play_takes_the_prepared_phrase_when_the_person_leaves_the_goal(stands: dict[str, run.Stand], said: str, kept: bool) -> None:
    """До двух переписываний, потом заготовка; запись помнит, кто говорил."""
    cell, main = Cell("whole", "get_balances", "a"), next(c for c in grid.CLIENTS if c.id == "main")
    talk = cells_goal.build(ctx_of(stands, cell, main), 0)
    played = run.play(stands["a"], cell, talk, random.Random(1), Parrot(said))
    assert (played.log[0]["sent"] == said) is kept and played.outcome == "passed", (played.why, played.log)
    assert played.spoke == ("модель" if kept else "заготовка")


def test_person_may_correct_himself_before_the_prepared_phrase() -> None:
    cell, tries = Cell("whole", "get_balances", "a"), iter(("Хочу кредит", "переведи 100 рублей", "какой остаток на счёте?"))
    assert run._first(cell, Talk("Узнать остаток.", [Turn("сколько денег", Rule())]), lambda: next(tries), random.Random(1)) == "какой остаток на счёте?"


def test_report_says_who_spoke() -> None:
    rows = [rec("whole:get_balances:a", "passed", spoke="модель"), rec("slang:get_balances:a", "passed", spoke="заготовка")]
    assert "сказал «человек»-модель — 1, вышел из роли и сказала заготовка — 1" in report.headline(report.build("t", rows))[1]


def test_talk_replayed_after_the_person_failed_is_built_for_the_new_seat(monkeypatch: pytest.MonkeyPatch) -> None:
    """«Человек» отошёл от цели — клетку играют заново заготовкой: гость вошёл второй раз, его получатели — уже с другими номерами."""
    real, calls = run.play, []

    def play(st: run.Stand, cell: Cell, talk: Talk, rng: random.Random, human: Any = None) -> run.Played:
        calls.append(talk.expect.doc.get("counterparty_id"))  # type: ignore[union-attr]
        return run.Played("off", ["отошёл от цели"], human_fault=["отошёл от цели"]) if len(calls) == 1 else real(st, cell, talk, rng, None)

    class Spend:
        usd, calls = D("0"), 0

    monkeypatch.setattr(run, "play", play)
    monkeypatch.setattr(run, "_human", lambda st, client: SimpleNamespace(spend=Spend(), say=lambda *a, **kw: ""))
    cell, guest = Cell("whole", "create_payment_draft", "a"), next(n for n, c in enumerate(grid.clients_of("a")) if c.id == "guest")
    turn = next(t for t in range(len(grid.CLIENTS)) if grid.client_of(cell, t, 0).id == "guest")
    monkeypatch.setattr(run, "stand", lambda bank, stub, real=run.stand: real(bank, True))
    rec = run.one(run.Job(cell.key, 0, turn, 5), stub=False)
    assert guest >= 0 and rec["client"] == "guest" and rec["replayed"] and len(calls) == 2 and calls[0] != calls[1]
    assert rec["outcome"] == "passed", rec["why"]


def test_cancelling_another_document_is_noticed(stands: dict[str, run.Stand]) -> None:
    """Человек назвал документ не из списка, а отменён стоявший в списке (банк Б: «26110010» → отменён № 26110012) — не то."""
    cell, main = Cell("no_field", "cancel_document", "a"), next(c for c in grid.CLIENTS if c.id == "main")
    ctx = ctx_of(stands, cell, main)
    owner, talk = ctx.client_id, cells_goal.build(ctx, 1)
    assert len(talk.turns) == 2 and run.play(stands["a"], cell, talk, random.Random(1)).outcome == "passed"

    def cancel_first(st: run.Stand, obs: Any) -> None:
        doc = next((d for d in st.core.data.documents if ops.val(d.status) == "DRAFT" and d.client_id == owner), None)
        if doc is None:
            return
        doc.status = type(doc.status)("CANCELLED")

    played = spoiled(stands, cell, "main", cancel_first, talk=cells_goal.build(ctx_of(stands, cell, main), 1))
    assert played.outcome == "wrong" and any("об отмене речи не было" in w for w in played.why), played.why
    unasked = spoiled(stands, BALANCE, "main", cancel_first)
    assert unasked.outcome == "wrong", "чтение, а документ отменён"


def test_fallen_worker_leaves_cells_unplayed_not_red(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Рабочий процесс упал (память, остановка) — остальные клетки не сыграны, а не «сбой» помощника."""
    from concurrent.futures import Future
    from concurrent.futures.process import BrokenProcessPool

    class Pool:
        def __init__(self, *a: Any, **kw: Any) -> None:
            self.n = 0

        def __enter__(self) -> Pool:
            return self

        def __exit__(self, *a: Any) -> None:
            return None

        def submit(self, fn: Any, job: Any) -> Future[Any]:
            self.n += 1
            f: Future[Any] = Future()
            if self.n == 1:
                f.set_result({"cell": job[0].cell, "variant": job[0].variant, "outcome": "passed", "client": "main", "goal": "x", "turns": [], "why": []})
            else:
                f.set_exception(BrokenProcessPool("упал"))
            return f

    monkeypatch.setattr(run, "REPORTS", tmp_path)
    monkeypatch.setattr(run, "ProcessPoolExecutor", Pool)
    assert run.main(["--stub", "--round", "t9", "--op", "get_balances", "--kind", "whole", "--kind", "slang", "--no-report"]) == 0
    assert [r["outcome"] for r in run.load("t9")] == ["passed"] and "--resume" in capsys.readouterr().out

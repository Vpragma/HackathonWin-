"""Несколько платежей одной фразы (круг проверяющих 3: А2, А6, А9, А20): деньги — тому, кого назвали, и за то, что назвали.

У каждого платежа свой получатель, сумма и назначение — из своего куска фразы. Вопрос и ответ относятся к одному из них.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import itertools
from typing import Any

import pytest

from apps.agent.core import several
from apps.agent.llm.base import LLMRequest, LLMResponse, ToolCall
from apps.agent.llm.stub import StubProvider
from apps.agent.tests.test_round2_money import Both, text_of


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("several"))
    with s.client:
        yield s


def made(site: Both, talk: Any, a: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(получатель, сумма, назначение) документов ответа — в том порядке, в каком их показывает ответ."""
    rows = {d.id: d for d in site.documents(talk)}
    docs = [rows[p["document_id"]] for p in a["pending_actions"]]
    return [(d.payee_name, f"{d.amount:.2f}", d.purpose) for d in docs]


def has(rows: list[tuple[str, str, str]], *wanted: tuple[str, str, str]) -> None:
    assert len(rows) == len(wanted), rows
    for who, amount, what in wanted:
        assert any(who in r[0] and r[1] == amount and what in r[2] for r in rows), (wanted, rows)


# --- А2: вопрос об одном платеже, ответ — только ему ------------------------------------------------------------------------
TWO_A = ["заплати савицкому олегу 50 за доставку и стройдреву 100 за доски", "заплати стройдреву 100 за доски и савицкому олегу 50 за доставку",
         "переведи 50 савицкому олегу за доставку, а также 100 стройдреву за доски", "заплати за доставку савицкому олегу 50 и за доски стройдреву 100"]  # fmt: skip


@pytest.mark.parametrize("said", TWO_A)
@pytest.mark.parametrize(("pick", "who"), [("o1", "ООО «Стройдрев»"), ("o2", "ООО «СтройДревПром»")])
def test_the_answer_belongs_to_one_payment(site, said, pick, who):
    talk = site.talk("a")
    asked = talk.send(said)
    assert asked["kind"] == "clarification" and not asked["pending_actions"], asked["summary"]
    question = asked["summary"].replace("\xa0", " ")
    assert "100,00 BYN" in question and "за доски" in question and "50,00" not in question  # о каком платеже вопрос
    a = talk.press(pick)
    has(made(site, talk, a), ("Савицкий Олег", "50.00", "доставку"), (who, "100.00", "доски"))
    assert not any("доставку" in r[2] and "доски" in r[2] for r in made(site, talk, a))


def test_answer_by_name(site):
    talk = site.talk("a")
    talk.send(TWO_A[0])
    has(made(site, talk, talk.send("стройдревпром")), ("Савицкий Олег", "50.00", "доставку"), ("СтройДревПром", "100.00", "доски"))


NAMESAKES = {
    "first": ("заплати савицкому 60 за сборку и связь-онлайн 25 за интернет", "o2", ("Савицкий Олег", "60.00", "сборку"), ("Связь-Онлайн", "25.00", "интернет")),
    "second": ("заплати связь-онлайн 25 за интернет и савицкому 60 за сборку", "o1", ("Савицкий Алексей", "60.00", "сборку"), ("Связь-Онлайн", "25.00", "интернет")),
}


@pytest.mark.parametrize("case", list(NAMESAKES))
def test_namesake_in_one_of_the_payments(site, case):
    said, pick, *wanted = NAMESAKES[case]
    talk = site.talk("a")
    asked = talk.send(said)
    assert asked["kind"] == "clarification" and "60,00" in asked["summary"] and "25,00" not in asked["summary"]
    has(made(site, talk, talk.press(pick)), *wanted)


@pytest.mark.parametrize(("first", "second"), list(itertools.product(["o1", "o2"], repeat=2)))
def test_namesakes_in_both_payments(site, first, second):
    """Вопросы по очереди: сначала о первом платеже, потом о втором; ни один ответ не попадает в соседний."""
    stroy = {"o1": "ООО «Стройдрев»", "o2": "ООО «СтройДревПром»"}
    sav = {"o1": "Савицкий Алексей", "o2": "Савицкий Олег"}
    talk = site.talk("a")
    q1 = talk.send("заплати стройдреву 70 за фанеру и савицкому 60 за сборку")
    assert q1["kind"] == "clarification" and "70,00" in q1["summary"] and "фанеру" in q1["summary"]
    q2 = talk.press(first)
    assert q2["kind"] == "clarification" and "60,00" in q2["summary"] and "сборку" in q2["summary"] and not q2["pending_actions"]
    has(made(site, talk, talk.press(second)), (stroy[first], "70.00", "фанеру"), (sav[second], "60.00", "сборку"))


def test_two_gurko_in_bank_b(site):
    talk = site.talk("b")
    asked = talk.send("заплати гурко 40 за ремонт и лапа-фарм 30 за бинты")
    assert asked["kind"] == "clarification" and "40,00" in asked["summary"] and "ремонт" in asked["summary"]
    pick = next(o["id"] for o in asked["options"] if "Денис" in o["label"])
    has(made(site, talk, talk.press(pick)), ("Гурко Денис", "40.00", "ремонт"), ("Лапа-Фарм", "30.00", "бинты"))


def test_stop_word_drops_the_whole_phrase(site):
    talk = site.talk("a")
    talk.send(TWO_A[0])
    before = len(site.documents(talk))
    a = talk.send("не надо")
    assert a["kind"] == "answer" and len(site.documents(talk)) == before


# --- А6, А9: каждому — назначение из своего куска ------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["теплодому 50 за воду и нить-связи 20 за инет", "нить-связи 20 за инет и теплодому 50 за воду",
                                  "заплати теплодому 50 за воду, нить-связи 20 за инет", "заплати за воду теплодому 50 и за инет нить-связи 20"])  # fmt: skip
def test_each_payment_has_its_own_purpose(site, said):
    talk = site.talk("b")
    a = talk.send(said)
    has(made(site, talk, a), ("Теплодом", "50.00", "воду"), ("Нить-Связь", "20.00", "инет"))
    docs = {d.payee_name: d for d in site.documents(talk) if d.status == "DRAFT"}
    assert "инет" not in docs["ООО «Теплодом»"].purpose and "вод" not in docs["ООО «Нить-Связь»"].purpose


@pytest.mark.parametrize("said", ["оплати счета стеклодекора и лаккраски", "оплати счета лаккраски и стеклодекора", "аплати щета стеклодекора и лаккраски",
                                  "аплаци рахунки стеклодекора и лаккраски", "оплоти сщета стеклодекора и лаккраски"])  # fmt: skip
def test_invoices_of_two_payees(site, said):
    talk = site.talk("a")
    a = talk.send(said)
    rows = made(site, talk, a)
    has(rows, ("Стеклодекор", "410.00", "Оплата по счёту № 64 от"), ("ЛакКраска", "640.00", "Оплата по счёту № 1183 от"))


def test_three_payments_and_a_part_of_the_name(site):
    talk = site.talk("b")
    a = talk.send("заплати 100 гурко павлу за аренду, а также 20 пчёлке за отчёт и 30 лапа-фарм за бинты")
    has(made(site, talk, a), ("Гурко Павел", "100.00", "аренду"), ("Пчёлка-Учёт", "20.00", "отчёт"), ("Лапа-Фарм", "30.00", "бинты"))


def test_one_sum_for_each(site):
    talk = site.talk("a")
    a = talk.send("переведи ковалёву и связь-онлайн по 15 за доставку")
    has(made(site, talk, a), ("Ковалёв", "15.00", "доставку"), ("Связь-Онлайн", "15.00", "доставку"))


def test_question_about_one_names_it_and_the_rest_is_not_lost(site):
    """Одному за что — не сказано: вопрос называет этот платёж, второй после ответа не теряется и чужого не получает."""
    talk = site.talk("b")
    asked = talk.send("заплати теплодому 55 и лапа-фарм 25")
    assert asked["kind"] == "clarification" and "Теплодом" in asked["summary"] and "55,00" in asked["summary"]
    second = talk.send("за воду")
    assert second["kind"] == "clarification" and "Лапа-Фарм" in second["summary"] and "25,00" in second["summary"]
    talk.send("за бинты")
    docs = {d.payee_name: d.purpose for d in site.documents(talk) if d.status == "DRAFT" and d.amount in (55, 25)}
    assert "воду" in docs["ООО «Теплодом»"] and "бинты" in docs["ООО «Лапа-Фарм»"] and "воду" not in docs["ООО «Лапа-Фарм»"]


@pytest.mark.parametrize("said", ["заплати ковалёву 100 за воду", "сколько я заплатил ковалёву и савицкому олегу", "заплати ковалёву или савицкому олегу 100 за воду?",
                                  "напомни заплатить ковалёву 100 и связь-онлайн 20"])  # fmt: skip
def test_other_phrases_go_their_usual_way(site, said):
    talk = site.talk("a")
    assert len(talk.send(said)["pending_actions"]) <= 1


# --- итог ответа: номера, предупреждения и один остаток ---------------------------------------------------------------------------
def test_numbers_warnings_and_one_rest(site):
    talk = site.talk("a")
    a = talk.send("заплати савицкому олегу 50 за доставку и ковалёву 30 за воду")
    said = text_of(a)
    docs = [d for d in site.documents(talk) if d.status == "DRAFT" and d.amount in (50, 30)]
    assert len(a["pending_actions"]) == 2 and all(f"№ {d.number} —" in said for d in docs)
    row = next(line for line in said.split("\n") if f"№ {next(d.number for d in docs if d.amount == 50)} —" in line)
    assert "исключении" in row  # предупреждение — рядом со своим документом
    assert said.count("останется") == 1 and "Вместе спишется" in a["summary"]


# --- сторож: модель перепутала ------------------------------------------------------------------------------------------------------
class Model(StubProvider):
    """Модель, которая подставляет второму платежу назначение первого, а сумму — чужую."""

    name = "test-mixed"

    def __init__(self, calls: list[ToolCall]) -> None:
        super().__init__()
        self.first = calls
        self.asked = 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.asked += 1
        if self.asked == 1:
            return LLMResponse(tool_calls=self.first, stop_reason="tool_use", model=self.name)
        return LLMResponse(text="Готово.", model=self.name)


@pytest.mark.security
def test_guard_fixes_what_the_model_mixed_up(tmp_path, monkeypatch):
    """Разбор фразы выключен — работает только сторож: чужое назначение и чужая сумма в документ не попадают."""

    async def nothing(orch, run):
        return False

    monkeypatch.setattr(several, "plan", nothing)
    s = Both(tmp_path)
    calls = [ToolCall(id="m1", name="create_payment_draft", arguments={"counterparty_id": "cp", "amount": "20", "purpose": "Оплата за инет"}),
             ToolCall(id="m2", name="create_payment_draft", arguments={"counterparty_id": "cp2", "amount": "20", "purpose": "Оплата за инет"})]  # fmt: skip
    with s.client:
        talk = s.talk("b")
        cps = {c.name: c.id for c in s.banks["b"].state.core.data.counterparties if c.client_id == talk.client_id}
        calls[0].arguments["counterparty_id"] = cps["ООО «Теплодом»"]
        calls[1].arguments["counterparty_id"] = cps["ООО «Нить-Связь»"]
        s.client.app.state.agent.orchestrator.provider = Model(calls)
        a = talk.send("заплати теплодому 50 за воду и нить-связи 20 за инет")
        rows = made(s, talk, a)
    assert ("ООО «Теплодом»", "50.00", "Оплата за воду") in rows, rows
    assert all("инет" not in r[2] for r in rows if "Теплодом" in r[0]), rows


@pytest.mark.security
def test_chosen_payee_does_not_replace_the_one_the_person_named(site):
    """Даже без разбора фразы: у вызова свой получатель, человек назвал его рядом с другим — ответ на вопрос его не заменит."""
    import asyncio
    from types import SimpleNamespace as NS

    from apps.agent.tools.ops.payment import _own_payee

    core = site.banks["a"].state.core.data
    sav, stroy = (next(c for c in core.counterparties if n in c.name and c.client_id == "cl_main") for n in ("Савицкий Олег", "«Стройдрев»"))

    class Gw:
        async def directory(self):
            from apps.mockbank import views

            rows = [c for c in core.counterparties if c.client_id == "cl_main"]
            return [views.counterparty(site.banks["a"].state.core, c) for c in rows]

    said = "заплати савицкому олегу 50 за доставку и стройдреву 100 за доски"
    ctx = NS(labeler=NS(unmask_text=lambda x: x), session=NS(known={}, message=said), gw=Gw())
    assert asyncio.run(_own_payee(ctx, sav.id, stroy.id)) == sav.id
    assert asyncio.run(_own_payee(ctx, stroy.id, stroy.id)) == stroy.id
    ctx.session.message = "заплати савицкому 50 за доставку"
    assert asyncio.run(_own_payee(ctx, "cp_nobody", sav.id)) == sav.id

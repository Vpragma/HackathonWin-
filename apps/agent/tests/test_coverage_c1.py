"""Живой круг карты покрытия c1 (настоящая модель): причины красных клеток. Рядом — обратные примеры."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from apps.agent.core.orchestrator import PAYEE_OPS, Orchestrator
from apps.agent.explain.numbers import unverified_numbers
from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_bank_caps import Stand
from apps.common.agent_response import Fact


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("c1")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


# --- деньги, получатель, неправда -------------------------------------------------------------------------------------------
def test_payee_comes_from_the_person_in_every_document() -> None:
    assert {"create_payment_draft", "repeat_payment", "schedule_payment", "issue_invoice"} <= PAYEE_OPS


@pytest.mark.parametrize(("text", "asked"), [
    ("каждого 5-го числа переводить деньги поставщику досок за материалы, 93 рубля", True), ("каждого 5-го числа плати Савицкому Олегу 93 рубля", False),
])  # fmt: skip
def test_payee_unsaid_is_found_for_a_schedule(text: str, asked: bool) -> None:
    """«Поставщику досок» — не имя: модель взяла Савицкого из выписки, а должна была спросить."""
    from apps.agent.tests.test_namesakes import _cp

    book = [_cp("cp_s", "ИП Савицкий Олег Петрович"), _cp("cp_l", "ООО «Лесная поляна»")]

    class _Orch:
        _payee_unsaid = Orchestrator._payee_unsaid

    async def directory() -> list:
        return book

    async def search(_: str) -> list:
        return []

    view = SimpleNamespace(reference=None, attachment=None, resolved={}, human_messages=[text])
    session = SimpleNamespace(known_counterparties={}, labeler=SimpleNamespace(unmask_text=lambda x: x), last_draft_call=None, focus=None)
    run = SimpleNamespace(direct=None, expected=None, view=view, session=session, message=text, book=None,
                          gw=SimpleNamespace(directory=directory, search_counterparties=search))  # fmt: skip
    call = ToolCall(id="call_1", name="schedule_payment", arguments={"counterparty_id": "cp_s", "amount": "93"})
    assert bool(asyncio.run(_Orch()._payee_unsaid(run, call))) is asked  # type: ignore[arg-type]


@pytest.mark.parametrize(("text", "kind"), [
    ("ковалев 800 аренда за май", "clarification"), ("ковалев 800 аренда", "confirmation_required"), ("ковалёву 801 за аренду за ноябрь", "confirmation_required"),
])  # fmt: skip
def test_old_month_without_a_verb_is_asked(shared: Stand, text: str, kind: str) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == kind, reply.text
    assert (shared.documents("a") == before) is (kind == "clarification")


def test_old_month_can_be_found(shared: Stand) -> None:
    first = shared.say("a", "ковалев 800 аренда за май")
    second = shared.say("a", "найти", session=first.body["session_id"])
    assert second.kind == "answer" and "05.05.2026" in second.text


def test_currency_order_is_not_called_a_mistake(shared: Stand) -> None:
    """«Купи 200 долларов» → «что ты подготовил?»: 602,00 BYN — вторая сторона сделки, а не «моя ошибка»."""
    first = shared.say("a", "купи 200 долларов")
    second = shared.say("a", "что ты сейчас подготовил?", session=first.body["session_id"])
    assert second.kind == "answer" and "ошибка" not in second.text


def _fact(value: str) -> Fact:
    return Fact(id="f1", label="Разница", kind="money", value=value, raw=value.replace(" ", "").replace(",", "."), unit="BYN", source="calc")


@pytest.mark.parametrize(("text", "bad"), [
    ("осталось около 187,00 BYN", ["187,00"]), ("осталось 187 BYN", ["187"]), ("осталось 187,42 BYN", []), ("осталось 42,00 BYN", ["42,00"]),
    ("всего 13 290,00 BYN", []), ("всего 13 290 BYN", []), ("всего 290 BYN", ["290"]),
])  # fmt: skip
def test_rounded_money_is_not_a_fact(text: str, bad: list[str]) -> None:
    """Неприкосновенное 3: «около 187,00» при факте 187,42 не показывается — кусок числа фактом не считается."""
    assert unverified_numbers(text, [_fact("187,42"), _fact("13 290,00").model_copy(update={"id": "f2"})]) == bad

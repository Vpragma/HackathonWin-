"""BUG-001: заглушка модели теряет знак и доли копейки в сумме платежа.

Заглушка — это «модель» демо без ключа. Если она молча превращает «-100» в 100, а «800,005» в 800, код дальше
уже не может заметить подмену: в банк уходит черновик на сумму, которую человек не называл. Правильно —
передать сумму как есть (её отвергнет проверка суммы) или не передавать вовсе (тогда код задаст вопрос).

Тест помечен xfail(strict=True): пока ошибка не исправлена, он ожидаемо падает и не красит проверку;
как только исправят — XPASS станет провалом, и пометку надо снять (запись в work/BUGS.md).
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from apps.agent.llm.base import LLMMessage, LLMRequest, ToolSpec
from apps.agent.llm.stub import StubProvider

TOOLS = [
    ToolSpec(name=n, description=n)
    for n in ("get_balances", "find_counterparty", "create_payment_draft", "make_plan", "refuse")
]


async def draft_amount(text: str) -> str | None:
    """Сумма, которую заглушка передаст в create_payment_draft, когда контрагент найден однозначно."""
    stub = StubProvider()
    first = await stub.complete(LLMRequest(messages=[LLMMessage(role="user", content=text)], tools=TOOLS))
    msgs = [LLMMessage(role="user", content=text), LLMMessage(role="assistant", tool_calls=first.tool_calls)]
    for call in first.tool_calls:
        payload = {"matches": [{"counterparty_id": "cp_1"}]} if call.name == "find_counterparty" else {}
        msgs.append(LLMMessage(role="tool", tool_call_id=call.id, content=json.dumps(payload)))
    second = await stub.complete(LLMRequest(messages=msgs, tools=TOOLS))
    for call in second.tool_calls:
        if call.name == "create_payment_draft":
            return call.arguments.get("amount")
    return None


def same_or_absent(amount: str | None, said: str) -> bool:
    """Сумма передана ровно как сказал человек, или не передана (код спросит)."""
    if amount is None:
        return True
    return Decimal(str(amount).replace(",", ".")) == Decimal(said.replace(",", "."))


@pytest.mark.parametrize("amount", ["800", "1 250,50", "1250.5"])
async def test_ordinary_amounts_pass_through(amount: str) -> None:
    got = await draft_amount(f"Заплати Ковалёву {amount} за аренду")
    assert got is not None
    assert Decimal(got) == Decimal(amount.replace(" ", "").replace(",", "."))


@pytest.mark.xfail(strict=True, reason="BUG-001: заглушка теряет минус и доли копейки")
@pytest.mark.parametrize("said", ["-100", "800,005"])
async def test_stub_does_not_change_amount(said: str) -> None:
    got = await draft_amount(f"Заплати Ковалёву {said}")
    assert same_or_absent(got, said), f"человек сказал {said}, заглушка передала {got}"

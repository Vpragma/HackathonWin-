"""Запасная модель и потолок расхода за всё время (запись человека 02.12 11:45, п. 1)."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import pytest

from apps.agent.llm.base import LLMError, LLMMessage, LLMRequest, LLMResponse, LLMUsage
from apps.agent.llm.budget import BudgetGuard, SpendLedger
from apps.agent.llm.contour import innermost
from apps.agent.llm.failover import Failover
from apps.agent.llm.stub import StubProvider


class Fake:
    def __init__(self, name: str, fail: str | None = None) -> None:
        self.name, self.model, self.fail, self.calls = name, name, fail, 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.fail:
            raise LLMError(self.fail, "сбой")
        return LLMResponse(text=f"ответ {self.name}", model=self.name, usage=LLMUsage(cost_usd=Decimal("1.5")))

    async def health(self):
        return "не рабочий" if self.fail else "рабочий"


REQ = LLMRequest(messages=[LLMMessage(role="user", content="привет")])


@pytest.mark.parametrize("code", ["LLM_RATE_LIMIT", "LLM_TIMEOUT", "LLM_UNAVAILABLE"])
def test_backup_answers_when_main_is_down(code: str) -> None:
    main, spare = Fake("claude-sonnet-5-5", code), Fake("claude-haiku-5-5")
    events: list[dict] = []
    got = asyncio.run(Failover(main, spare, on_switch=events.append).complete(REQ))
    assert got.model == "claude-haiku-5-5" and spare.calls == 1
    assert events and events[0]["error_code"] == f"{code}_FAILOVER"


@pytest.mark.parametrize("code", ["LLM_AUTH", "LLM_REFUSAL", "LLM_BAD_REQUEST"])
def test_backup_does_not_cure_refusal_or_key(code: str) -> None:
    main, spare = Fake("claude-sonnet-5-5", code), Fake("claude-haiku-5-5")
    with pytest.raises(LLMError):
        asyncio.run(Failover(main, spare).complete(REQ))
    assert spare.calls == 0


def test_innermost_is_main_model() -> None:
    main = Fake("claude-sonnet-5-5")
    guard = BudgetGuard(Failover(main, Fake("claude-haiku-5-5")), StubProvider(), SpendLedger(__import__("pathlib").Path("x")), Decimal("10"))
    assert innermost(guard) is main


def test_total_cap_survives_new_day(tmp_path) -> None:
    day = [date(2026, 12, 2)]
    ledger = SpendLedger(tmp_path / "spend.json", today=lambda: day[0])
    guard = BudgetGuard(Fake("claude-sonnet-5-5"), StubProvider(), ledger, Decimal("100"), total_usd=Decimal("3"))
    asyncio.run(guard.complete(REQ))
    asyncio.run(guard.complete(REQ))
    assert ledger.spent_total() == Decimal("3.0") and guard.exhausted()
    day[0] = date(2026, 12, 3)  # новые сутки: суточный счёт с нуля, за всё время — нет
    assert ledger.spent() == Decimal("0") and ledger.spent_total() == Decimal("3.0")
    assert guard.exhausted()
    got = asyncio.run(guard.complete(REQ))
    assert got.model.startswith("stub")


def test_old_ledger_file_counts_as_total(tmp_path) -> None:
    path = tmp_path / "spend.json"
    path.write_text('{"day": "2026-12-01", "usd": "4.5", "calls": 3, "tokens_in": 0, "tokens_out": 0}', encoding="utf-8")
    ledger = SpendLedger(path, today=lambda: date(2026, 12, 2))
    assert ledger.spent() == Decimal("0") and ledger.spent_total() == Decimal("4.5")

"""Скорость чтения (docs/13, «чтение — до 4 секунд»): прогон haiku-2 показал, что из 139 медленных чтений 104
закончились шаблоном — второй вызов модели писал текст, который всё равно не показывается.

- Операция просит итог шаблоном и просьба в реплике одна — последний вызов модели не делается.
- Данные получены, а текст модели не успевает к пределу — итог собирает код из тех же данных.
- Две просьбы в одной реплике и документы — без сокращений: модель доводит дело.
"""

from __future__ import annotations

import asyncio
import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

from apps.agent.core import intent
from apps.agent.llm.base import LLMMessage, LLMRequest, LLMResponse, ToolCall
from apps.agent.llm.budget import BudgetGuard, SpendLedger, estimate_tokens
from apps.agent.llm.stub import StubProvider
from apps.agent.tests.conftest import Service, make_service


class Scripted:
    """Модель: первым вызовом просит операцию, вторым пишет текст — с задержкой, как медленная сеть."""

    name = "test-scripted"

    def __init__(self, first: list[ToolCall], text: str = "Ответ модели.", delay: float = 0.0) -> None:
        self.first = first
        self.text = text
        self.delay = delay
        self.calls = 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(tool_calls=self.first, stop_reason="tool_use", model=self.name)
        await asyncio.sleep(self.delay)
        return LLMResponse(text=self.text, model=self.name)

    async def health(self) -> str:
        return "рабочий"


def _service(tmp_path: Path, provider: Scripted, deadline: float | None = None) -> Service:
    s = make_service(tmp_path, provider=provider)
    if deadline is not None:
        s.app.state.agent.orchestrator.settings.read_deadline_s = deadline
    return s


def _events(s: Service) -> list[dict]:
    return [json.loads(line) for line in s.journal_text().splitlines() if line.strip()]


def test_template_answer_needs_no_second_model_call(tmp_path: Path) -> None:
    model = Scripted([ToolCall(id="c1", name="get_fx_rates", arguments={"currency": "USD"})])
    s = _service(tmp_path, model)
    with s.client:
        resp = s.chat("Какой курс доллара?")
    assert resp["kind"] == "answer"
    assert model.calls == 1  # итог — шаблон операции: текст модели не нужен
    assert resp["summary_source"] == "template"
    assert "USD" in resp["summary"] or "доллар" in resp["summary"].lower()
    assert "текст модели не нужен" in s.journal_text()


def test_two_asks_in_one_message_let_the_model_continue(tmp_path: Path) -> None:
    model = Scripted([ToolCall(id="c1", name="get_fx_rates", arguments={"currency": "USD"})])
    s = _service(tmp_path, model)
    with s.client:
        s.chat("Какой курс доллара и сколько у меня на счёте?")
    assert model.calls == 2  # вторая просьба в реплике: модель может позвать вторую операцию


def test_slow_model_text_does_not_hold_a_read(tmp_path: Path) -> None:
    model = Scripted([ToolCall(id="c1", name="get_balances", arguments={})], delay=3.0)
    s = _service(tmp_path, model, deadline=1.2)
    with s.client:
        started = time.perf_counter()
        resp = s.chat("Сколько у меня денег?")
        took = time.perf_counter() - started
    assert took < 2.2, took  # модель «писала» бы 3 секунды
    assert resp["kind"] == "answer"
    assert resp["summary_source"] == "template"
    assert "4 870,40" in resp["summary"].replace(" ", " ")
    events = _events(s)
    assert any(e.get("error_code") == "MODEL_SLOW" for e in events)
    cut = [e for e in events if e.get("event") == "llm_call" and e.get("error_code") == "LLM_DEADLINE"]
    assert cut and int(cut[0]["tokens_in"]) > 0  # прерванный вызов учтён в расходе по оценке


def test_fast_model_text_is_still_shown(tmp_path: Path) -> None:
    model = Scripted(
        [ToolCall(id="c1", name="get_balances", arguments={})], text="Денег хватает: 4 870,40 BYN.", delay=0.05
    )
    s = _service(tmp_path, model, deadline=3.0)
    with s.client:
        resp = s.chat("Сколько у меня денег?")
    assert resp["kind"] == "answer"
    assert model.calls == 2
    assert "MODEL_SLOW" not in s.journal_text()


@pytest.mark.parametrize(
    ("said", "two"),
    [
        ("сколько на счёте и какой курс доллара", True),
        ("покажи выписку, потом проверь Ковалёва", True),
        ("дай остаток и курс", True),
        ("Когда платить налог? Сколько?", True),
        ("покажи, сколько я потратил", False),
        ("Сколько я потратил на кофе и такси?", False),
        ("какой курс доллара", False),
        ("покажи курс доллара и евро", False),
        ("глянь, что с платежом", False),
    ],
)
def test_several_asks(said: str, two: bool) -> None:
    assert intent.several_asks(said) is two


def test_cancelled_model_call_still_counts_in_the_daily_budget(tmp_path: Path) -> None:
    class Slow:
        name = "slow"
        model = "claude-haiku-5-5"

        async def complete(self, req: LLMRequest) -> LLMResponse:
            await asyncio.sleep(5)
            raise AssertionError("не дождались бы")

        async def health(self) -> str:
            return "рабочий"

    ledger = SpendLedger(tmp_path / "spend.json")
    guard = BudgetGuard(Slow(), StubProvider(), ledger, Decimal("10"))
    req = LLMRequest(system="ж" * 25_000, messages=[LLMMessage(role="user", content="Сколько у меня денег?")])
    assert estimate_tokens(req) >= 10_000

    async def run() -> None:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(guard.complete(req), 0.05)

    asyncio.run(run())
    assert ledger.spent() > 0


def test_no_time_left_means_no_model_call_at_all(tmp_path: Path) -> None:
    model = Scripted([ToolCall(id="c1", name="get_balances", arguments={})], delay=3.0)
    s = _service(tmp_path, model, deadline=0.3)
    with s.client:
        resp = s.chat("Сколько у меня денег?")
    assert model.calls == 1  # данные есть, а на текст модели времени нет: её и не зовём
    assert resp["summary_source"] == "template"
    assert "MODEL_SLOW" in s.journal_text()


def test_transfer_to_self_goes_to_the_personal_card(tmp_path: Path) -> None:
    """«переведи себе 2,5 тыс» (корпус, H-624): «себе» — личная карта, а не вопрос «На какой счёт?»."""
    model = Scripted([ToolCall(id="c1", name="create_own_transfer", arguments={"amount": "2500"})])
    s = _service(tmp_path, model)
    with s.client:
        resp = s.chat("переведи себе 2,5 тыс")
    assert resp["kind"] == "confirmation_required", resp["summary"]
    assert any("личную карту" in a["text"] for a in resp["assumptions"])


class ReadThenText:
    """Модель прочитала календарь и написала текст вместо документа — и так дважды."""

    name = "test-read-then-text"

    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[str] = []

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        self.prompts.append(req.messages[-1].content or "")
        if self.calls == 1:
            return LLMResponse(
                tool_calls=[ToolCall(id="c1", name="list_obligations", arguments={})],
                stop_reason="tool_use",
                model=self.name,
            )
        return LLMResponse(text="Ближайшие обязательные платежи — в календаре.", model=self.name)

    async def health(self) -> str:
        return "рабочий"


def test_model_that_only_read_is_finished_by_code(tmp_path: Path) -> None:
    """«перечисли взносы за работников» → модель показала календарь и остановилась (корпус, H-232; docs/19, круг 2):
    просьба понятна целиком, и документ доводит код — второй попытки модели человек не ждёт."""
    model = ReadThenText()
    s = make_service(tmp_path, provider=model)
    with s.client:
        resp = s.chat("перечисли взносы за работников")
    assert resp["kind"] == "confirmation_required", resp["summary"]
    assert "ФСЗН" in resp["summary"] and "290,00" in resp["summary"]
    assert model.calls == 2


def test_model_that_only_read_is_asked_once_for_the_document(tmp_path: Path) -> None:
    """Просьба прямая, но целиком коду не понятна (получатель не назван): код один раз возвращает ход модели."""
    model = ReadThenText()
    s = make_service(tmp_path, provider=model)
    with s.client:
        s.chat("переведи поставщику за фурнитуру")
    assert model.calls >= 3
    assert any("просил подготовить документ" in p for p in model.prompts)

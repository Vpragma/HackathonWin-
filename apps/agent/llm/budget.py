"""Счётчик расхода и предохранитель бюджета на настоящую модель.

Расход за сутки хранится в файле `llm_spend.json` в каталоге данных сервиса. Превысили
`AGENT_LLM_BUDGET_USD` — дальше отвечает запасной провайдер (заглушка), а в журнал уходит событие
`LLM_BUDGET_EXCEEDED`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from apps.agent.llm.base import HealthState, LLMError, LLMProvider, LLMRequest, LLMResponse, LLMUsage
from apps.common.clock import SystemClock
from apps.common.settings import LLM_PRICES_USD_PER_MTOK

MILLION = Decimal(1_000_000)

# Цены — из общих настроек проекта (CLAUDE.md, «Модель внутри продукта и деньги»).
PRICES: dict[str, tuple[Decimal, Decimal]] = dict(LLM_PRICES_USD_PER_MTOK)
# Неизвестная модель считается по самой дорогой цене из таблицы: лучше остановиться раньше.
FALLBACK_PRICE = max(PRICES.values(), key=lambda p: p[1])
FREE_PREFIXES = ("stub", "record:stub")


# Haiku 5.5: запрос длиннее 100 тыс. токенов идёт по второй цене.
LONG_PROMPT_TOKENS = 100_000
LONG_PROMPT_PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-haiku-5-5": (Decimal("0.50"), Decimal("2.50")),
}


CACHE_WRITE_FACTOR = Decimal("1.25")  # запись в кэш на 5 минут
CACHE_READ_FACTOR = Decimal("0.1")  # чтение из кэша


def cost_usd(
    model: str, input_tokens: int, output_tokens: int, cache_write_tokens: int = 0, cache_read_tokens: int = 0
) -> Decimal:
    if model.startswith(FREE_PREFIXES):
        return Decimal("0")
    if cache_write_tokens or cache_read_tokens:
        price_in, price_out = PRICES.get(model, FALLBACK_PRICE)
        cached = Decimal(cache_write_tokens) * CACHE_WRITE_FACTOR + Decimal(cache_read_tokens) * CACHE_READ_FACTOR
        return ((Decimal(input_tokens) + cached) * price_in + Decimal(output_tokens) * price_out) / MILLION
    if input_tokens > LONG_PROMPT_TOKENS and model in LONG_PROMPT_PRICES:
        price_in, price_out = LONG_PROMPT_PRICES[model]
        return (Decimal(input_tokens) * price_in + Decimal(output_tokens) * price_out) / MILLION
    price_in, price_out = PRICES.get(model, FALLBACK_PRICE)
    return (Decimal(input_tokens) * price_in + Decimal(output_tokens) * price_out) / MILLION


def estimate_tokens(req: LLMRequest) -> int:
    """Вход запроса в токенах — грубо, по длине текста (около 2,5 знака на токен для русского). Нужен, когда ответа
    модели не дождались: запрос ушёл и оплачен, а счётчика токенов в ответе нет."""
    size = len(req.system) + len(req.system_dynamic)
    for m in req.messages:
        size += len(m.content or "")
        if m.tool_calls:
            size += len(json.dumps([c.model_dump() for c in m.tool_calls], ensure_ascii=False))
    for t in req.tools:
        size += len(t.name) + len(t.description) + len(json.dumps(t.input_schema, ensure_ascii=False))
    return int(size / 2.5)


def estimated_usage(model: str, req: LLMRequest) -> LLMUsage:
    """Расход прерванного запроса: весь вход по цене входа без кэша, выход — ноль. С запасом, не в обрез."""
    tokens = estimate_tokens(req)
    return LLMUsage(input_tokens=tokens, cost_usd=cost_usd(model, tokens, 0))


def _today() -> date:
    return SystemClock().today()


class SpendLedger:
    """Расход за текущие сутки по Минску. Файл переживает перезапуск сервиса."""

    def __init__(self, path: Path, today: Callable[[], date] = _today) -> None:
        self.path = path
        self.today = today

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError, OSError):
            data = {}
        if data.get("day") != self.today().isoformat():
            # новые сутки: суточный счёт с нуля, счёт за всё время переходит дальше
            data = {"day": self.today().isoformat(), "usd": "0", "calls": 0, "tokens_in": 0, "tokens_out": 0,
                    "total_usd": str(data.get("total_usd") or data.get("usd") or "0")}  # fmt: skip
        data.setdefault("total_usd", str(data.get("usd") or "0"))
        return data

    def spent(self) -> Decimal:
        return Decimal(str(self._read()["usd"]))

    def spent_total(self) -> Decimal:
        """Расход за всё время, что ведётся этот файл: для потолка проекта."""
        return Decimal(str(self._read()["total_usd"]))

    def add(self, usage: LLMUsage) -> Decimal:
        data = self._read()
        total = Decimal(str(data["usd"])) + usage.cost_usd
        data.update(
            usd=str(total),
            total_usd=str(Decimal(str(data["total_usd"])) + usage.cost_usd),
            calls=int(data.get("calls", 0)) + 1,
            tokens_in=int(data.get("tokens_in", 0)) + usage.input_tokens,
            tokens_out=int(data.get("tokens_out", 0)) + usage.output_tokens,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        return total

    def snapshot(self) -> dict[str, Any]:
        return self._read()


EventSink = Callable[[dict[str, Any]], None]


@dataclass
class StandSpend:
    """Свой потолок расхода стенда для жюри за запуск (docs/15, раздел 1, п. 9) — поверх суточного предохранителя."""

    cap_usd: Decimal
    spent_usd: Decimal = Decimal("0")

    @property
    def exhausted(self) -> bool:
        return self.spent_usd >= self.cap_usd

    def add(self, usd: Decimal) -> None:
        self.spent_usd += usd


# Реплика участника стенда или гостя сайта: на время хода ставится его счёт расхода (у гостей — `GuestSpend` из
# apps/agent/guests.py с тем же видом); выбран потолок — отвечает запасной провайдер.
STAND_SPEND: ContextVar[StandSpend | None] = ContextVar("hw_stand_spend", default=None)


class BudgetGuard:
    """Обёртка над провайдером: считает расход и при превышении бюджета переключает на запасной."""

    def __init__(
        self,
        inner: LLMProvider,
        fallback: LLMProvider,
        ledger: SpendLedger,
        budget_usd: Decimal,
        on_event: EventSink | None = None,
        total_usd: Decimal | None = None,
    ) -> None:
        self.inner = inner
        self.fallback = fallback
        self.ledger = ledger
        self.budget_usd = Decimal(budget_usd)
        self.total_usd = None if total_usd is None else Decimal(total_usd)
        self.on_event = on_event
        self._lock = asyncio.Lock()
        self.name = inner.name

    def exhausted(self) -> bool:
        if self.total_usd is not None and self.ledger.spent_total() >= self.total_usd:
            return True
        return self.ledger.spent() >= self.budget_usd

    def _emit(self, payload: dict[str, Any]) -> None:
        if self.on_event is not None:
            self.on_event(payload)

    async def complete(self, req: LLMRequest) -> LLMResponse:
        stand = STAND_SPEND.get()
        if stand is not None and stand.exhausted:
            # стенд выбрал свой потолок: дальше правила, главный показ не страдает
            return await self.fallback.complete(req)
        if self.exhausted():
            self._emit(
                {
                    "event": "error",
                    "actor": "system",
                    "error_code": "LLM_BUDGET_EXCEEDED",
                    "result_brief": f"Расход за сутки {self.ledger.spent()} USD (предел {self.budget_usd}), "
                    f"за всё время {self.ledger.spent_total()} USD (предел {self.total_usd or '—'}); "
                    f"ответ даёт {self.fallback.name}",
                }
            )
            return await self.fallback.complete(req)
        try:
            resp = await self.inner.complete(req)
        except asyncio.CancelledError:
            # ход не дождался ответа (предел ожидания чтения): запрос ушёл — расход по оценке, чтобы предохранитель
            # не занижал траты
            lost = estimated_usage(getattr(self.inner, "model", self.name), req)
            self.ledger.add(lost)
            if stand is not None:
                stand.add(lost.cost_usd)
            raise
        usage = resp.usage
        if usage.cost_usd == 0 and (usage.input_tokens or usage.output_tokens):
            usage = usage.model_copy(update={"cost_usd": cost_usd(resp.model, usage.input_tokens, usage.output_tokens)})
            resp = resp.model_copy(update={"usage": usage})
        async with self._lock:
            total = self.ledger.add(usage)
            if stand is not None:
                stand.add(usage.cost_usd)
        if total >= self.budget_usd:
            self._emit(
                {
                    "event": "error",
                    "actor": "system",
                    "error_code": "LLM_BUDGET_EXCEEDED",
                    "result_brief": (f"Бюджет на сутки исчерпан: {total} USD. Дальше отвечает {self.fallback.name}"),
                }
            )
        return resp

    async def health(self) -> HealthState:
        try:
            return await self.inner.health()
        except LLMError:
            return "не рабочий"

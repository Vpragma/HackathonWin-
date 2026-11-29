"""Подключение к банкам. `AGENT_BANK_ADAPTER`: `a` — банк А по HTTP, `b` — банк Б по HTTP, `memory` — в памяти.

`BankConnector` живёт всё время работы сервиса и держит общие ресурсы: HTTP-клиенты или банк в памяти.
Он выдаёт только `BankGateway` (чтение и черновики). Адаптер подписи из этих же ресурсов собирает
модуль подтверждения (`apps/agent/confirm/signing.py`) — больше нигде.

Банков по HTTP два, и оба подключены сразу (пункт 3.8). Какой из них обслуживает запрос, решает вход человека:
интерфейс банка, в который он вошёл, присылает заголовок `X-Bank`. Заголовок только выбирает адаптер — кто
спрашивает, по-прежнему определяет пропуск, который проверяет сам банк: пропуск банка А в банке Б не действует.
"""

from __future__ import annotations

from contextvars import ContextVar

import httpx

from apps.agent.gateway.bank_a import BankAGateway
from apps.agent.gateway.bank_b import BankBGateway
from apps.agent.gateway.memory import MemoryBank, MemoryGateway

try:  # чтение второй волны пишет dev-bank (Р-45); нет пакета — работают базовые адаптеры
    from apps.agent.gateway.wave2 import BankAGatewayWave2, MemoryGatewayWave2, extend_memory_bank
except ImportError:  # pragma: no cover
    BankAGatewayWave2, MemoryGatewayWave2, extend_memory_bank = BankAGateway, MemoryGateway, None
try:  # «Деньги под контролем» (docs/10): отчёты, кредит, карты с возвратом
    from apps.agent.gateway.money import BankAGatewayMoney, MemoryGatewayMoney, extend_money
except ImportError:  # pragma: no cover
    BankAGatewayMoney, MemoryGatewayMoney, extend_money = BankAGatewayWave2, MemoryGatewayWave2, None
from apps.common.bank import BankError, BankErrorCode, BankGateway
from apps.common.clock import Clock
from apps.common.settings import Settings

HEADER_BANK = "X-Bank"  # какой банк обслуживает запрос: "a" или "b"; нет заголовка — банк по умолчанию
# Банк текущего запроса. Ставит прослойка `BankChoice` из заголовка X-Bank; вне запроса — None.
CURRENT_BANK: ContextVar[str | None] = ContextVar("hw_current_bank", default=None)


class BankChoice:
    """Прослойка сервиса помощника: запоминает банк запроса на время его обработки."""

    def __init__(self, app) -> None:  # noqa: ANN001 — ASGI-приложение
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw = b""
        for name, value in scope.get("headers") or []:
            if name == b"x-bank":
                raw = value
        mark = CURRENT_BANK.set(raw.decode("latin-1").strip().lower()[:16] or None)
        try:
            await self.app(scope, receive, send)
        finally:
            CURRENT_BANK.reset(mark)


class BankConnector:
    def __init__(
        self,
        settings: Settings,
        *,
        memory_bank: MemoryBank | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        transport_b: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self.adapter = settings.bank_adapter
        self.memory_bank: MemoryBank | None = None
        self.http: httpx.AsyncClient | None = None
        self.http_b: httpx.AsyncClient | None = None
        if self.adapter == "memory":
            if memory_bank is None:
                from apps.agent.gateway.demo_data import build_demo_bank

                memory_bank = build_demo_bank(clock)
                if extend_memory_bank is not None:
                    extend_memory_bank(memory_bank)
                if extend_money is not None:
                    extend_money(memory_bank)
            self.memory_bank = memory_bank
        elif self.adapter in ("a", "b"):
            # оба банка подключены сразу; настройка называет только банк по умолчанию
            self.http = httpx.AsyncClient(base_url=settings.bank_url, transport=transport)
            self.http_b = httpx.AsyncClient(base_url=settings.bank_b_url, transport=transport_b)
        else:
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, f"Адаптер банка «{self.adapter}» ещё не подключён")

    @property
    def bank_name(self) -> str:
        return self.adapter

    @property
    def default_bank(self) -> str:
        return self.adapter

    @property
    def banks(self) -> list[str]:
        """Банки, с которыми помощник умеет работать в этом запуске."""
        return ["memory"] if self.memory_bank is not None else ["a", "b"]

    def pick(self, bank: str | None = None) -> str:
        """Банк запроса: названный явно, выбранный входом человека (X-Bank) или банк по умолчанию."""
        wanted = bank or CURRENT_BANK.get()
        return wanted if wanted in self.banks else self.default_bank

    def display_name(self, bank: str | None = None) -> str:
        return self.settings.bank_b_name if self.pick(bank) == "b" else self.settings.bank_name

    def gateway(self, access_token: str, *, trace_id: str | None = None, channel: str = "agent",
                bank: str | None = None) -> BankGateway:  # fmt: skip
        if self.memory_bank is not None:
            return MemoryGatewayMoney(self.memory_bank, access_token, trace_id=trace_id, channel=channel)
        assert self.http is not None and self.http_b is not None
        timeouts = {
            "read_timeout_s": self.settings.bank_read_timeout_s,
            "write_timeout_s": self.settings.bank_write_timeout_s,
        }
        if self.pick(bank) == "b":
            return BankBGateway(self.http_b, access_token, trace_id=trace_id, channel=channel, **timeouts)
        return BankAGatewayMoney(self.http, access_token, trace_id=trace_id, channel=channel, **timeouts)

    async def aclose(self) -> None:
        for client in (self.http, self.http_b):
            if client is not None:
                await client.aclose()

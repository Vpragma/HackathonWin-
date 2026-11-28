"""Подключение к банку по настройке `AGENT_BANK_ADAPTER`: `a` — HTTP к банку А, `memory` — банк в памяти.

`BankConnector` живёт всё время работы сервиса и держит общие ресурсы: HTTP-клиент или банк в памяти.
Он выдаёт только `BankGateway` (чтение и черновики). Адаптер подписи из этих же ресурсов собирает
модуль подтверждения (`apps/agent/confirm/signing.py`) — больше нигде.
"""

from __future__ import annotations

import httpx

from apps.agent.gateway.bank_a import BankAGateway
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


class BankConnector:
    def __init__(
        self,
        settings: Settings,
        *,
        memory_bank: MemoryBank | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self.adapter = settings.bank_adapter
        self.memory_bank: MemoryBank | None = None
        self.http: httpx.AsyncClient | None = None
        if self.adapter == "memory":
            if memory_bank is None:
                from apps.agent.gateway.demo_data import build_demo_bank

                memory_bank = build_demo_bank(clock)
                if extend_memory_bank is not None:
                    extend_memory_bank(memory_bank)
                if extend_money is not None:
                    extend_money(memory_bank)
            self.memory_bank = memory_bank
        elif self.adapter == "a":
            self.http = httpx.AsyncClient(base_url=settings.bank_url, transport=transport)
        else:
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, f"Адаптер банка «{self.adapter}» ещё не подключён")

    @property
    def bank_name(self) -> str:
        return self.adapter

    def gateway(self, access_token: str, *, trace_id: str | None = None, channel: str = "agent") -> BankGateway:
        if self.memory_bank is not None:
            return MemoryGatewayMoney(self.memory_bank, access_token, trace_id=trace_id)
        assert self.http is not None
        return BankAGatewayMoney(
            self.http,
            access_token,
            trace_id=trace_id,
            channel=channel,
            read_timeout_s=self.settings.bank_read_timeout_s,
            write_timeout_s=self.settings.bank_write_timeout_s,
        )

    async def aclose(self) -> None:
        if self.http is not None:
            await self.http.aclose()

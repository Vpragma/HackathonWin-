"""Подключение к банкам. `AGENT_BANK_ADAPTER`: `a` — банк А по HTTP, `b` — банк Б по HTTP, `memory` — в памяти.

`BankConnector` живёт всё время работы сервиса и держит общие ресурсы: HTTP-клиенты или банк в памяти.
Он выдаёт только `BankGateway` (чтение и черновики). Адаптер подписи из этих же ресурсов собирает
модуль подтверждения (`apps/agent/confirm/signing.py`) — больше нигде.

Банков по HTTP два, и оба подключены сразу (пункт 3.8). Какой из них обслуживает запрос, решает вход человека:
интерфейс банка, в который он вошёл, присылает заголовок `X-Bank`. Заголовок только выбирает адаптер — кто
спрашивает, по-прежнему определяет пропуск, который проверяет сам банк: пропуск банка А в банке Б не действует.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable
from contextvars import ContextVar

import httpx

from apps.agent.gateway.bank_a import BankAGateway
from apps.agent.gateway.bank_b import BankBGateway
from apps.agent.gateway.bank_tz import BankTzGateway, TzMemory
from apps.agent.gateway.memory import MemoryBank, MemoryGateway

try:  # чтение второй волны пишет dev-bank (Р-45); нет пакета — работают базовые адаптеры
    from apps.agent.gateway.wave2 import BankAGatewayWave2, MemoryGatewayWave2, extend_memory_bank
except ImportError:  # pragma: no cover
    BankAGatewayWave2, MemoryGatewayWave2, extend_memory_bank = BankAGateway, MemoryGateway, None
try:  # «Деньги под контролем» (docs/10): отчёты, кредит, карты с возвратом
    from apps.agent.gateway.money import BankAGatewayMoney, MemoryGatewayMoney, extend_money
except ImportError:  # pragma: no cover
    BankAGatewayMoney, MemoryGatewayMoney, extend_money = BankAGatewayWave2, MemoryGatewayWave2, None
from apps.agent.gateway.wire_log import WireLog
from apps.common.bank import BankError, BankErrorCode, BankGateway
from apps.common.bank_caps import BankCapabilities
from apps.common.clock import Clock
from apps.common.http_limits import LIMITS
from apps.common.settings import Settings

HEADER_BANK = "X-Bank"  # какой банк обслуживает запрос: "a" или "b"; нет заголовка — банк по умолчанию
CAPS_TTL_S = 60.0  # возможности банка меняются редко: спрашиваем раз в минуту, а не на каждом ходе
# Банк текущего запроса. Ставит прослойка `BankChoice` из заголовка X-Bank; вне запроса — None.
CURRENT_BANK: ContextVar[str | None] = ContextVar("hw_current_bank", default=None)


class BankChoice:
    """Прослойка сервиса помощника: запоминает банк запроса на время его обработки.

    Заголовок назвал банк, которого помощник не знает, — отказ 400 до любой обработки. Молча взять банк по умолчанию
    нельзя: в него ушёл бы пропуск клиента другого банка. `known` — имена подключённых банков, `refusal` — тело отказа.
    """

    def __init__(self, app, known: Iterable[str] = (), refusal: Callable[[], dict] | None = None) -> None:  # noqa: ANN001
        self.app = app
        self.known = frozenset(known)
        self.refusal = refusal or (lambda: {"error": {"code": "BAD_REQUEST"}})

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        said = {v.decode("latin-1").strip().lower() for n, v in scope.get("headers") or [] if n == b"x-bank"} - {""}
        if self.known and (len(said) > 1 or said - self.known):
            body = json.dumps(self.refusal(), ensure_ascii=False).encode("utf-8")
            head = [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode())]
            await send({"type": "http.response.start", "status": 400, "headers": head})
            await send({"type": "http.response.body", "body": body})
            return
        mark = CURRENT_BANK.set(next(iter(said), None))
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
        transport_tz: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self.adapter = settings.bank_adapter
        self.wire_log = WireLog()  # запросы и ответы банка по ходам — для экрана «как помощник спросил банк»
        self._caps: dict[str, tuple[float, BankCapabilities]] = {}
        self.memory_bank: MemoryBank | None = None
        self.http: httpx.AsyncClient | None = None
        self.http_b: httpx.AsyncClient | None = None
        self.http_tz: httpx.AsyncClient | None = None  # банк из ТЗ хакатона: подключён, если есть файлы организаторов
        self.tz_memory = TzMemory()
        self.clock = clock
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
            self.http = httpx.AsyncClient(base_url=settings.bank_url, transport=transport, limits=LIMITS)
            self.http_b = httpx.AsyncClient(base_url=settings.bank_b_url, transport=transport_b, limits=LIMITS)
            if settings.bank_tz_on or transport_tz is not None:
                self.http_tz = httpx.AsyncClient(base_url=settings.bank_tz_url, transport=transport_tz, limits=LIMITS)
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
        if self.memory_bank is not None:
            return ["memory"]
        return ["a", "b", "tz"] if self.http_tz is not None else ["a", "b"]

    @property
    def known_names(self) -> frozenset[str]:
        """Какие имена банков можно назвать в X-Bank. Банк в памяти один, привычные имена значат его же."""
        return frozenset({*self.banks, "a", "b"}) if self.memory_bank is not None else frozenset(self.banks)

    def pick(self, bank: str | None = None) -> str:
        """Банк запроса: названный явно, выбранный входом человека (X-Bank) или, если никакой не назван, банк по
        умолчанию. Назван неизвестный — отказ: пропуск одного банка не должен уйти в другой."""
        wanted = bank or CURRENT_BANK.get()
        if not wanted:
            return self.default_bank
        if wanted not in self.known_names:
            raise BankError(BankErrorCode.ACCESS_DENIED, "Такого банка помощник не знает",
                            details={"reason": "unknown_bank"})  # fmt: skip
        return wanted if wanted in self.banks else self.default_bank

    def client_of(self, bank: str) -> httpx.AsyncClient:
        """HTTP-клиент банка — для адаптера подписи (signing_adapters.py)."""
        client = {"b": self.http_b, "tz": self.http_tz}.get(bank, self.http)
        assert client is not None
        return client

    def display_name(self, bank: str | None = None) -> str:
        names = {"b": self.settings.bank_b_name, "tz": self.settings.bank_tz_name}
        return names.get(self.pick(bank), self.settings.bank_name)

    def gateway(self, access_token: str, *, trace_id: str | None = None, channel: str = "agent",
                bank: str | None = None) -> BankGateway:  # fmt: skip
        if self.memory_bank is not None:
            return MemoryGatewayMoney(self.memory_bank, access_token, trace_id=trace_id, channel=channel)
        assert self.http is not None and self.http_b is not None
        timeouts = {
            "read_timeout_s": self.settings.bank_read_timeout_s,
            "write_timeout_s": self.settings.bank_write_timeout_s,
        }
        picked = self.pick(bank)
        if picked == "tz":
            assert self.http_tz is not None
            gw = BankTzGateway(self.http_tz, access_token, trace_id=trace_id, channel=channel, memory=self.tz_memory,
                               bank_name=self.settings.bank_tz_name, clock=self.clock, **timeouts)  # fmt: skip
        elif picked == "b":
            gw = BankBGateway(self.http_b, access_token, trace_id=trace_id, channel=channel, **timeouts)
        else:
            gw = BankAGatewayMoney(self.http, access_token, trace_id=trace_id, channel=channel, **timeouts)
        gw.wire_log = self.wire_log
        return gw

    async def capabilities(self, gateway: BankGateway, bank: str | None = None) -> BankCapabilities:
        """Что умеет банк — от его переходника. Переходник возможностей не описывает или банк не ответил — пустой
        список: ничего не запрещаем, последнее слово за банком."""
        key = self.pick(bank)
        cached = self._caps.get(key)
        if cached is not None and time.monotonic() - cached[0] < CAPS_TTL_S:
            return cached[1]
        ask = getattr(gateway, "get_capabilities", None)
        if ask is None:
            return BankCapabilities()
        try:
            caps = await ask()
        except BankError:
            return BankCapabilities()
        self._caps[key] = (time.monotonic(), caps)
        return caps

    def forget(self, token: str) -> None:
        """Человек вышел: реквизиты из его счетов (фото, PDF) больше не нужны."""
        mark = "|" + hashlib.sha256(token.encode()).hexdigest()[:12]
        for entry in [e for e in self.tz_memory.from_files if e.endswith(mark)]:
            del self.tz_memory.from_files[entry]

    async def aclose(self) -> None:
        for client in (self.http, self.http_b, self.http_tz):
            if client is not None:
                await client.aclose()

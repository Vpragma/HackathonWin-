"""Доступ помощника к реестрам для проверки получателя (пункт 4.1). Только чтение по УНП.

Два источника с одним интерфейсом:
- `HttpPayeeRegistry` — сервис реестров по HTTP (`apps/registry`, в прототипе — имитация);
- `LocalPayeeRegistry` — те же записи той же функцией, без сети: для тестов, сценариев и банка в памяти.

Реестр не ответил — это не «записей нет», а «не удалось проверить»: `RegistryUnavailable`. Платёж проверка не
блокирует никогда: решает человек.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any, Protocol

import httpx

from apps.agent import texts
from apps.common.agent_response import RegistryCheck, RegistryReason
from apps.common.clock import Clock
from apps.common.money import format_date
from apps.common.settings import IDLE_CONNECTION_S

RED = {"liquidation", "excluded", "bankruptcy"}
YELLOW = {"high_risk", "enforcement"}
DOWN_PAUSE_S = 15.0  # столько не спрашиваем молчащий сервис


class RegistryUnavailable(Exception):
    """Сервис реестров не ответил или ответил не по формату."""


class PayeeRegistry(Protocol):
    name: str

    async def check(self, unp: str) -> RegistryCheck: ...


def _text(key: str, fallback: str) -> str:
    return texts.t_or(key, fallback)


def to_check(records: list[dict[str, Any]], checked_at: datetime) -> RegistryCheck:
    """Записи реестров → результат для карточки подписи: цвет, причины словами, даты сведений."""
    findings = {str(r.get("finding")) for r in records}
    level = "red" if findings & RED else "yellow" if findings & YELLOW else "green"
    reasons: list[RegistryReason] = []
    for row in records:
        finding = str(row.get("finding") or "")
        if level != "green" and finding == "active":
            continue  # «действует» рядом с записью о риске только шумит
        registry = str(row.get("registry") or "")
        try:
            as_of = format_date(date.fromisoformat(str(row.get("as_of"))))
        except ValueError:
            as_of = ""
        reasons.append(
            RegistryReason(
                registry=_text(f"registry.registries.{registry}", registry),
                finding=_text(f"registry.findings.{finding}", finding),
                as_of=as_of,
            )
        )
    return RegistryCheck(level=level, reasons=reasons, checked_at=checked_at)


class HttpPayeeRegistry:
    name = "registry_http"

    def __init__(self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = 2.5):
        idle = httpx.Limits(keepalive_expiry=IDLE_CONNECTION_S)
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), transport=transport, limits=idle)
        self._timeout_s = timeout_s
        self._down_until = 0.0

    async def check(self, unp: str) -> RegistryCheck:
        # реестры входят в каждый платёж: молчащий сервис второй платёж подряд не ждёт — честно «не смог проверить»
        if time.monotonic() < self._down_until:
            raise RegistryUnavailable("нет связи с сервисом реестров")
        try:
            resp = await self._client.get("/v1/check", params={"unp": unp}, timeout=self._timeout_s)
        except httpx.HTTPError as exc:
            self._down_until = time.monotonic() + DOWN_PAUSE_S
            raise RegistryUnavailable("нет связи с сервисом реестров") from exc
        if resp.status_code != 200:
            raise RegistryUnavailable(f"сервис реестров ответил {resp.status_code}")
        try:
            data = resp.json()
            records = [r for r in data["records"] if isinstance(r, dict)]
            checked_at = datetime.fromisoformat(str(data["checked_at"]))
        except (ValueError, KeyError, TypeError) as exc:
            raise RegistryUnavailable("сервис реестров ответил не по формату") from exc
        return to_check(records, checked_at)

    async def aclose(self) -> None:
        await self._client.aclose()


class LocalPayeeRegistry:
    """Без сети: записи считает та же функция, что и в сервисе реестров."""

    name = "registry_local"

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.down = False  # тесты: «реестр не отвечает»

    async def check(self, unp: str) -> RegistryCheck:
        if self.down:
            raise RegistryUnavailable("сервис реестров выключен")
        from apps.registry.app import records_for

        return to_check(records_for(unp, self._clock.today()), self._clock.now())

    async def aclose(self) -> None:
        return None

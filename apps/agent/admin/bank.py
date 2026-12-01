"""Служебные точки учебного банка для пульта: список клиентов, пульт сбоев, сброс данных.

Ходит с тем же служебным ключом, что пульт сбоев и стенд; до браузера ключ не доходит. Банк в памяти (тесты) служебных
точек не имеет — тогда честное «банк не отвечает».
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

from typing import Any

import httpx

from apps.common.http_limits import LIMITS

HEADER = "X-Service-Key"


class BankServiceError(Exception):
    pass


class BankServicePoint:
    def __init__(self, base_url: str, key: str | None, transport: httpx.AsyncBaseTransport | None = None, enabled: bool = True) -> None:
        self.enabled = enabled and bool(key)
        headers = {HEADER: key} if key else {}
        self._client = httpx.AsyncClient(base_url=base_url, transport=transport, timeout=8.0, headers=headers, limits=LIMITS)

    def __repr__(self) -> str:
        return "BankServicePoint(key=***)"

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        if not self.enabled:
            raise BankServiceError("служебные точки банка недоступны")
        try:
            r = await self._client.request(method, path, json=body)
        except httpx.HTTPError as exc:
            raise BankServiceError(type(exc).__name__) from exc
        if r.status_code >= 400:
            raise BankServiceError(str(r.status_code))
        return r.json()

    async def clients(self) -> list[dict[str, Any]]:
        return (await self._call("GET", "/_service/clients"))["items"]

    async def guests(self) -> dict[str, Any]:
        return await self._call("GET", "/_service/guests")

    async def set_guests(self, is_open: bool) -> dict[str, Any]:
        return await self._call("POST", "/_service/guests", {"open": is_open})

    async def state(self) -> dict[str, Any]:
        return await self._call("GET", "/_service/state")

    async def documents(self, ids: list[str]) -> list[dict[str, Any]]:
        """Состояние документов по их номерам записи: что с ними сейчас, знает только банк."""
        return (await self._call("POST", "/_service/documents/status", {"ids": ids[:200]}))["items"]

    async def signatures(self) -> dict[str, int]:
        """Исполненные документы банка и сколько из них — без подписи человека."""
        return await self._call("GET", "/_service/signatures")

    async def faults(self) -> dict[str, Any]:
        return await self._call("GET", "/_service/faults")

    async def add_fault(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._call("POST", "/_service/faults", body)

    async def clear_faults(self) -> dict[str, Any]:
        return await self._call("DELETE", "/_service/faults")

    async def reset(self) -> dict[str, Any]:
        return await self._call("POST", "/_service/reset", {})

    async def aclose(self) -> None:
        await self._client.aclose()

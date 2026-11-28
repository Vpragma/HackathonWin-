"""Служебные точки сервиса помощника: выключатель помощника (BACKLOG 2.18).

Доступ — только по служебному ключу (тот же `HW_BANK_SERVICE_KEY`, что у пульта сбоев банка): ключ знает запуск
и прокси показа, до браузера он не доходит. Ключ не задан — точек нет (404), как у банка.

    GET  /_service/assistant                       → {"enabled", "disabled_clients"}
    POST /_service/assistant {"enabled": false}    → отключить помощника целиком
    POST /_service/assistant {"enabled": false, "client_id": "cl_main"} → отключить для одного клиента

Отключение не трогает ни банк, ни модуль подтверждения: счета, документы и подпись работают как обычно.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/_service", tags=["служебное"])
HEADER = "X-Service-Key"


class AssistantSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    client_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _denied(request: Request) -> JSONResponse | None:
    key = request.app.state.agent.settings.service_key
    if not key:
        return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Нет такого адреса"}})
    given = request.headers.get(HEADER, "")
    if not hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8")):
        return JSONResponse(status_code=403, content={"error": {"code": "ACCESS_DENIED", "message": "Нет доступа"}})
    return None


def _state(request: Request) -> dict:
    store = request.app.state.agent.store
    return {"enabled": store.assistant_enabled, "disabled_clients": sorted(store.disabled_clients)}


@router.get("/assistant")
async def assistant_state(request: Request):
    return _denied(request) or _state(request)


@router.post("/assistant")
async def assistant_switch(body: AssistantSwitch, request: Request):
    denied = _denied(request)
    if denied is not None:
        return denied
    svc = request.app.state.agent
    store = svc.store
    if body.client_id is None:
        store.assistant_enabled = body.enabled
    elif body.enabled:
        store.disabled_clients.discard(body.client_id)
    else:
        store.disabled_clients.add(body.client_id)
    svc.journal.emit(
        trace_id="system",
        session_id="system",
        user="system",
        event="policy_check",
        actor="system",
        tool="assistant_switch",
        status="ok" if body.enabled else "warning",
        result_brief=("включён" if body.enabled else "отключён") + (" для одного клиента" if body.client_id else ""),
    )
    return _state(request)

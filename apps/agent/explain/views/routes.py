"""Маршруты паспорта платежа, «Почему так?» и выгрузки журнала (BACKLOG 2.6, 2.15; Р-46, Р-31, Р-32).

    GET /v1/documents/{document_id}/passport   → PaymentPassport
    GET /v1/traces/{trace_id}                  → список JournalEvent (как раньше)
    GET /v1/traces/{trace_id}?level=1|2|3      → «Почему так?»: одна строка; шаги и проверки; полный след
    GET /v1/traces/{trace_id}/export           → JSONL для выгрузки (файл trace-<id>.jsonl)

Кто спрашивает — определяет пропуск access_token (как у остальных маршрутов помощника). Владелец проверяется везде:
документ читается у банка пропуском того, кто спрашивает (чужой — банк отвечает NOT_FOUND), след — по меткам
пользователя в журнале. Чужое и несуществующее — одинаковый 404.

Подключение — одной строкой в apps/agent/app.py: `install(app)`. Маршруты встают впереди остальных, поэтому
GET /v1/traces/{trace_id} отвечает отсюда и с ?level, и без него.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse, Response

from apps.agent.explain.errors import explain_bank_error
from apps.agent.explain.views.build import build_passport, owned, why_view
from apps.common.bank import BankError, BankErrorCode

router = APIRouter(prefix="/v1", tags=["объяснение"])
TRACE_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


def not_found(entity: str = "document") -> JSONResponse:
    info = explain_bank_error(BankError(BankErrorCode.NOT_FOUND, details={"entity": entity}),
                              values={"query": "", "place": ""})  # fmt: skip
    return JSONResponse(status_code=404, content={"error": info.model_dump(mode="json")})


async def who(request: Request, authorization: str | None):
    from apps.agent.api import identify  # тот же вход, что у остальных маршрутов помощника

    return await identify(request, authorization)


def owned_events(request: Request, trace_id: str, user_label: str):
    if not TRACE_ID_RE.match(trace_id):
        return None
    events = request.app.state.agent.journal.by_trace(trace_id)
    return events if owned(events, user_label) else None


@router.get("/documents/{document_id}/passport")
async def passport(document_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Паспорт платежа: кто попросил, как понято, какие данные и проверки, кто и чем подписал, путь по статусам."""
    ident = await who(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    try:
        gw = svc.connector.gateway(ident.access_token, channel="agent", bank=ident.bank or None)
        doc = await gw.get_document(document_id)
    except BankError as err:
        if err.code in (BankErrorCode.NOT_FOUND, BankErrorCode.ACCESS_DENIED):
            return not_found()
        return JSONResponse(status_code=503, content={"error": explain_bank_error(err).model_dump(mode="json")})
    events = svc.journal.by_trace(doc.trace_id) if doc.trace_id else []
    events = [e for e in events if e.user == ident.user_label]  # в паспорт идут только события самого человека

    # Ход ещё в памяти сервиса — точные проверки и факты по паре «черновик + отпечаток» и допущения ответа.
    checks = facts = assumptions = None
    fraud = None
    labeler = None
    rec = svc.store.document(document_id)
    if rec is not None and rec.owner == ident.client_id:
        fraud = rec.checks.fraud  # антимошенник: признаки не зависят от правок черновика
        if rec.checks.fingerprint == doc.fingerprint:
            checks, facts = rec.checks.checks, rec.checks.facts
        sess = svc.store.owned_session(rec.session_id, ident.client_id)
        labeler = sess.labeler if sess is not None else None
    turn = svc.store.owned_turn(doc.trace_id, ident.client_id) if doc.trace_id else None
    if turn is not None and turn.response is not None:
        assumptions = turn.response.assumptions
    return build_passport(
        doc,
        events,
        user_label=ident.user_label,
        now=svc.clock.now(),
        checks=checks,
        facts=facts,
        assumptions=assumptions,
        labeler=labeler,
        fraud=fraud,
    )


@router.get("/traces/{trace_id}")
async def trace(
    trace_id: str,
    request: Request,
    level: int | None = Query(default=None, ge=1, le=3, description="1 — коротко, 2 — шаги и проверки, 3 — след"),
    authorization: str | None = Header(default=None),
):
    ident = await who(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    events = owned_events(request, trace_id, ident.user_label)
    if events is None:
        return not_found("trace")
    if level is None:
        return [e.model_dump(mode="json") for e in events]
    svc = request.app.state.agent
    turn = svc.store.owned_turn(trace_id, ident.client_id)
    assumptions = turn.response.assumptions if turn is not None and turn.response is not None else None
    sess = svc.store.owned_session(turn.session_id, ident.client_id) if turn is not None else None
    return why_view(trace_id, events, level, assumptions=assumptions, labeler=sess.labeler if sess else None)


@router.get("/traces/{trace_id}/export")
async def export(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Выгрузка журнала запроса — JSON Lines, по событию на строку, с метками вместо персональных данных."""
    ident = await who(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    events = owned_events(request, trace_id, ident.user_label)
    if events is None:
        return not_found("trace")
    body = "".join(e.model_dump_json() + "\n" for e in events)
    headers = {"Content-Disposition": f'attachment; filename="trace-{trace_id}.jsonl"'}
    return Response(content=body.encode("utf-8"), media_type="application/x-ndjson; charset=utf-8", headers=headers)


def install(app: FastAPI) -> None:
    """Подключить маршруты к приложению помощника. Они встают впереди уже подключённых."""
    before = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[before:]
    del app.router.routes[before:]
    app.router.routes[0:0] = added

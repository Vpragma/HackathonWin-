"""Маршруты сервиса помощника (apps/common/CONTRACTS.md, раздел 6).

Кто спрашивает — определяет пропуск `access_token` в заголовке: по нему банк называет клиента. Пропуск уходит
только в адаптер банка; ни в модель, ни в журнал он не попадает. Чужой диалог, след или документ — 404.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from apps.agent import texts
from apps.agent.core import bank_caps
from apps.agent.core.sessions import Identity, Session
from apps.agent.explain.errors import explain_agent_error, explain_bank_error
from apps.agent.gateway.bank_tz import claims_of
from apps.agent.llm import contour
from apps.agent.llm.base import ToolCall
from apps.agent.privacy.labeler import user_label
from apps.agent.tools import repeats
from apps.common.agent_response import AgentErrorCode, ChatRequest, DocumentChecks, SessionHistory
from apps.common.bank import BankError, BankErrorCode

READ_ATTEMPTS = 3  # проверка пропуска — чтение: столько же попыток, сколько у чтений в цикле помощника

router = APIRouter(prefix="/v1", tags=["помощник"])


def _error(status: int, code: str, values: dict[str, Any] | None = None) -> JSONResponse:
    info = explain_agent_error(code, values)
    return JSONResponse(status_code=status, content={"error": info.model_dump(mode="json")})


def _not_found() -> JSONResponse:
    info = explain_bank_error(
        BankError(BankErrorCode.NOT_FOUND, details={"entity": "document"}), values={"query": "", "place": ""}
    )
    return JSONResponse(status_code=404, content={"error": info.model_dump(mode="json")})


# Чтение истории: разговоры, ходы, журнал. Перед ним пропуск подтверждает банк — по отозванному историю не отдаём.
HISTORY_RE = re.compile(r".*/v1/(?:sessions|handoffs|chat/turns|journal|documents|attachments)(?:/|$)")


@router.post("/logout")
async def logout(request: Request, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    """Человек вышел из банка: его пропуск помощник забывает сразу. Неизвестный пропуск — тот же ответ."""
    token = (authorization or "")[7:].strip()
    identities = request.app.state.agent.identities
    for key in [k for k in identities if k == token or k.endswith(f"|{token}")] if token else []:
        identities.pop(key, None)
    if token:
        request.app.state.agent.connector.forget(token)  # поля из приложенных счетов живут, пока человек в банке
    return {"out": True}


async def identify(request: Request, authorization: str | None) -> Identity | JSONResponse:
    if not authorization or not authorization.lower().startswith("bearer "):
        return _error(401, AgentErrorCode.UNAUTHORIZED.value)
    token = authorization[7:].strip()
    svc = request.app.state.agent
    bank = svc.connector.pick()  # банк, в который вошёл человек (X-Bank); пропуск проверит этот же банк
    cache_key = token if bank == svc.connector.default_bank else f"{bank}|{token}"
    cached = svc.identities.get(cache_key)
    history = request.method == "GET" and HISTORY_RE.match(request.url.path)
    if cached is not None and not history and not svc.guests.recheck(cache_key, cached):
        return cached
    backoff = svc.orchestrator.read_backoff_s
    attempt = 0
    while True:
        attempt += 1
        gw = svc.connector.gateway(token, channel="agent", bank=bank)
        try:
            profile = await gw.get_profile()
            break
        except BankError as err:
            if err.code is BankErrorCode.ACCESS_DENIED:
                svc.identities.pop(cache_key, None)
                return _error(401, AgentErrorCode.UNAUTHORIZED.value)
            if err.code is BankErrorCode.BANK_UNAVAILABLE and attempt < READ_ATTEMPTS:
                # как и чтения в цикле помощника: три попытки, потом честное «банк не отвечает» с числом попыток
                await asyncio.sleep(backoff[min(attempt - 1, len(backoff) - 1)] if backoff else 0)
                continue
            if cached is not None and history and not svc.guests.limited(cached):
                return cached  # банк молчит: отозван ли пропуск, не узнать; выход человека кеш уже почистил бы
            details = {**(err.details or {}), "attempts": attempt}
            info = explain_bank_error(BankError(err.code, err.message, field=err.field, details=details))
            return JSONResponse(status_code=503, content={"error": info.model_dump(mode="json")})
    # клиент второго банка — другой клиент: свои диалоги и свой журнал, даже если идентификаторы совпали
    client_id = profile.id if bank == svc.connector.default_bank else f"{profile.id}-{bank}"
    if (box := claims_of(token).get("box")) and bank == "tz":
        client_id = f"{client_id}~{str(box)[:8]}"  # копия данных посетителя: свои разговоры, свои документы
    ident = Identity(
        client_id=client_id,
        user_label=user_label(client_id),
        client_name=profile.short_name or profile.name,
        access_token=token,
        bank=bank,
    )
    svc.identities[cache_key] = ident
    _journal_identity(svc, gw, ident)
    return ident


def _journal_identity(svc: Any, gw: Any, ident: Identity) -> None:
    """Проверка входа — тоже запрос помощника к API банка (`GET /clients/{id}`): банк помечает его в своём журнале
    действий, значит и в журнале помощника он есть — метод, путь шаблоном, X-Request-ID, код, время (ТЗ, «Журнал
    действий»; экзамен s20: первый запрос свежего входа терялся)."""
    taken = getattr(gw, "exchanges", None)
    if not taken:
        return
    rows, taken[:] = list(taken), []
    for x in rows:
        status = int(x.get("status") or 0)
        ok = 200 <= status < 400
        svc.journal.emit(
            trace_id="identity", session_id="identity", user=ident.user_label, actor="bank", event="bank_response",
            tool="http_request", status="ok" if ok else "error",
            error_code=None if ok else (f"HTTP_{status}" if status else "NO_ANSWER"),
            duration_ms=int(x.get("ms") or 0),
            input={"method": x.get("method"), "path": x.get("route"), "request_id": x.get("request_id"),
                   "http_status": status, "operation": "get_profile"},
            result_brief=f"проверка входа: {x.get('method')} {x.get('route')} → {status if status else 'нет ответа'}",
        )  # fmt: skip


def _session(request: Request, ident: Identity, session_id: str | None) -> Session | None:
    sess = request.app.state.agent.store.session(session_id, ident.client_id)
    if sess is not None and sess.lock is None:
        sess.lock = asyncio.Lock()
    return sess


ATTACHMENT_ERRORS = {
    "ATTACHMENT_EMPTY": (415, "INVOICE_FILE_TYPE"),
    "ATTACHMENT_TYPE": (415, "INVOICE_FILE_TYPE"),
    "ATTACHMENT_CONTENT": (415, "INVOICE_FILE_TYPE"),
    "ATTACHMENT_TOO_BIG": (413, "INVOICE_FILE_TOO_LARGE"),
    "ATTACHMENT_LIMIT": (409, "INVOICE_FILE_LIMIT"),
    "ATTACHMENT_SHEET": (415, "SHEET_FILE_TYPE"),
    "ATTACHMENT_MACROS": (415, "SHEET_FILE_MACROS"),
    "ATTACHMENT_OLD_SHEET": (415, "SHEET_FILE_OLD"),
    "ATTACHMENT_HEAVY": (413, "SHEET_FILE_HEAVY"),
    "ATTACHMENT_SHEET_BIG": (413, "INVOICE_FILE_TOO_LARGE"),
}


NOSNIFF = {"X-Content-Type-Options": "nosniff"}  # вид файла называет сервис, браузер не угадывает


@router.post("/attachments")
async def upload_attachment(
    request: Request,
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    authorization: str | None = Header(default=None),
):
    """Файл в чат (docs/14): счёт PDF или фото. Хранится в памяти сервиса, виден только тому, кто его приложил,
    и только в его разговоре. Вид файла проверяется по содержимому, а не по имени."""
    from apps.agent.invoices.store import MAX_BYTES, AttachmentError

    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    sess = _session(request, ident, session_id)
    if sess is None:
        return _not_found()
    data = await file.read(MAX_BYTES + 1)
    svc = request.app.state.agent
    if svc.guests.sheet(ident, file.filename or "", file.content_type or ""):
        return _error(415, AgentErrorCode.GUEST_FILE_KIND.value)
    stop = svc.guests.file(ident, len(data))
    if stop is not None:
        return _error(429, *stop)
    try:
        att = svc.store.attachments.add(
            owner=ident.client_id, session_id=sess.id, name=file.filename or "", mime=file.content_type or "", data=data
        )
    except AttachmentError as err:
        status, code = ATTACHMENT_ERRORS.get(err.code, (415, "INVOICE_FILE_TYPE"))
        return _error(status, code, {"limit": "2 МБ" if err.code == "ATTACHMENT_SHEET_BIG" else "8 МБ"})
    svc.journal.emit(
        trace_id="attachment",
        session_id=sess.id,
        user=ident.user_label,
        event="user_message",
        actor="user",
        input={"attachment": {"id": att.id, "kind": att.kind, "size": att.size, "sha256": att.sha256[:16]}},
        result_brief=f"приложен файл: {att.kind}, {att.size} байт",
    )
    return {"attachment_id": att.id, "session_id": sess.id, "name": att.name, "size": att.size, "kind": att.kind}


@router.get("/attachments/{attachment_id}")
async def get_attachment(attachment_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Сам файл — для миниатюры в карточке подписи. Чужой или неизвестный — 404."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    att = request.app.state.agent.store.attachments.get(attachment_id, owner=ident.client_id)
    if att is None or not att.data:
        return _not_found()  # чужое, неизвестное или уже разобранное: файл удаляется сразу после разбора
    # таблицу браузер не показывает, а сохраняет: её содержимое — не страница сайта
    inline = "attachment" if att.kind == "sheet" else "inline"
    return Response(
        content=att.data,
        media_type=att.mime,
        headers={"Content-Disposition": inline, "Cache-Control": "private, max-age=600", **NOSNIFF},
    )


@router.post("/chat")
async def chat(body: ChatRequest, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    sess = _session(request, ident, body.session_id)
    if sess is None:
        return _not_found()
    svc = request.app.state.agent
    stop = svc.guests.message(ident, body.message or "", pressed=bool(body.option_id))
    if stop is not None:
        return _error(429, *stop)
    svc.guests.bind(ident)
    svc.guests.purge(svc.store, svc.identities)
    async with sess.lock:
        resp = await svc.orchestrator.handle(ident, body, sess)
    return resp.model_dump(mode="json")


@router.get("/assistant/mode")
async def assistant_mode(
    request: Request, authorization: str | None = Header(default=None), model: str | None = None
):
    """Чем помощник отвечает этому человеку сейчас: моделью или встроенными правилами — для честной строки на экране."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    bank = ident.bank or None
    general = svc.orchestrator.provider
    provider = svc.orchestrator.choice.provider(model, general, bank) or general  # чип: выбор этого посетителя
    exhausted = getattr(provider, "exhausted", None)
    # банк с закрытым контуром (банк из ТЗ): внешняя модель заменена правилами — и об этом строка на экране
    provider, _swapped = contour.provider_for(svc.settings, bank, provider, svc.orchestrator.fallback)
    rules = provider.name.startswith("stub") or svc.guests.rules_only(ident) or bool(exhausted and exhausted())
    note = texts.t("guest.rules_only") if rules and svc.settings.is_public else None
    out = {"rules_only": rules, "note": note, "max_message": svc.guests.max_message(ident)}
    if (line := contour.line(svc.settings, bank, provider.name)) is not None:
        out["contour"] = line  # только у банка с закрытым контуром: у остальных ответ прежний
    if (shown := contour.model_line(svc.settings, bank, provider.name, rules)) is not None:
        out["model_line"] = shown  # банк из ТЗ: строка «Модель: …» на экране — всегда
    if options := svc.orchestrator.choice.options(model, general, bank):
        out["models"] = options
    return out


class OperationRequest(BaseModel):
    """POST /v1/operations/{name}: одна операция реестра по имени — для внешних программ (канал MCP)."""

    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = None
    channel: str = "mcp"


def _direct_message(title: str, arguments: dict[str, Any]) -> str:
    """Что записать в журнал и в историю вместо реплики человека: название операции и её аргументы как есть."""
    parts = [f"{key}: {value}" for key, value in arguments.items() if value not in (None, "", [], {})]
    key = "mcp.direct_call" if parts else "mcp.direct_call_plain"
    return texts.t(key, title=title, arguments="; ".join(parts))[:4000]


@router.post("/operations/{name}")
async def call_operation(
    name: str, body: OperationRequest, request: Request, authorization: str | None = Header(default=None)
):
    """Прямой вызов операции внешней программой. Операции — только из реестра: чтение и черновики. Подписи и
    исполнения здесь нет и быть не может; черновик встаёт в ту же очередь на подпись в интернет-банке."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    op = svc.registry.get(name)
    # на сайте по ссылке вход для других ИИ закрыт: ни гостю, ни клиенту
    if op is None or svc.settings.is_public:
        return _error(404, AgentErrorCode.BAD_REQUEST.value)
    if name in svc.registry.disabled:
        return _error(409, AgentErrorCode.OPERATION_DISABLED.value)
    try:
        op.input_model.model_validate(body.arguments)
    except ValidationError:
        return _error(422, AgentErrorCode.BAD_REQUEST.value)
    sess = _session(request, ident, body.session_id)
    if sess is None:
        return _not_found()
    channel = body.channel if body.channel in ("mcp", "telegram") else "mcp"
    req = ChatRequest(message=_direct_message(op.info().title, body.arguments), session_id=sess.id, channel=channel)
    call = ToolCall(id="direct_1", name=name, arguments=body.arguments)
    async with sess.lock:
        resp = await svc.orchestrator.handle(ident, req, sess, direct=call)
    return resp.model_dump(mode="json")


def _sse(event: str, data: Any) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n".encode()


@router.post("/chat/stream")
async def chat_stream(body: ChatRequest, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    sess = _session(request, ident, body.session_id)
    if sess is None:
        return _not_found()
    svc = request.app.state.agent
    stop = svc.guests.message(ident, body.message or "", pressed=bool(body.option_id))
    if stop is not None:
        return _error(429, *stop)
    svc.guests.bind(ident)  # до создания задачи хода: задача берёт его с собой
    svc.guests.purge(svc.store, svc.identities)
    queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()

    async def emit(event: str, data: dict[str, Any]) -> None:
        await queue.put((event, data))

    async def work() -> None:
        try:
            async with sess.lock:
                await request.app.state.agent.orchestrator.handle(ident, body, sess, emit=emit)
        except Exception as exc:  # noqa: BLE001 — сбой сервиса: событие error и закрытие потока
            await queue.put(("error", {"code": AgentErrorCode.INTERNAL.value, "message": type(exc).__name__}))
        finally:
            await queue.put(None)

    task = asyncio.create_task(work())

    async def stream():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield _sse(*item)
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/chat/turns/{trace_id}")
async def turn(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    state = request.app.state.agent.store.owned_turn(trace_id, ident.client_id)
    if state is None or state.response is None:
        return _not_found()
    return state.response.model_dump(mode="json")


@router.get("/chat/turns/{trace_id}/wire")
async def turn_wire(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    """«Как помощник спросил банк»: настоящие запросы и ответы банка по этому ходу, в формате этого банка. Только
    владельцу хода; заголовков, пропусков и кодов в записи нет (apps/agent/gateway/wire_log.py)."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    found = svc.connector.wire_log.turn(trace_id) if svc.store.owned_turn(trace_id, ident.client_id) else None
    if found is None:
        return _not_found()
    return {**found, "bank": svc.connector.pick(ident.bank or None),
            "bank_name": svc.connector.display_name(ident.bank or None)}  # fmt: skip


@router.get("/banks/report")
async def banks_report(request: Request, authorization: str | None = Header(default=None)):
    """Сколько написано для второго банка и не тронуто ли ядро — числа считает код по файлам (docs/21, часть 2)."""
    from apps.agent.gateway.bank_report import report

    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    return report([{"id": b, "name": svc.connector.display_name(b)} for b in svc.connector.banks])


@router.get("/sessions/{session_id}")
async def session_history(session_id: str, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    sess = request.app.state.agent.store.owned_session(session_id, ident.client_id)
    if sess is None:
        return _not_found()
    return SessionHistory(session_id=sess.id, turns=sess.turns).model_dump(mode="json")


@router.get("/traces/{trace_id}")
async def trace(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    if svc.store.owned_turn(trace_id, ident.client_id) is None:
        return _not_found()
    return [e.model_dump(mode="json") for e in svc.journal.by_trace(trace_id)]


LLM_TEXT_LIMIT = 4000
LLM_LABEL_RE = re.compile(r"\[[A-ZА-ЯЁ_]+_\d+\]")


def llm_exchange(trace_id: str, index: int, entry: dict[str, Any]) -> dict[str, Any]:
    """Запись журнала обращения к модели → `LlmExchange` (apps/common/agent_response.py).

    Показывается то, что ушло в модель из разговора и данных банка, — с метками вместо имён, УНП и счетов.
    Служебная инструкция помощнику наружу не отдаётся: просьба показать её — отказ, и маршрут её не раскрывает.
    """
    from apps.common.agent_response import LlmExchange, LlmMessageView

    def calls(items: Any) -> list[dict[str, Any]]:
        return [{"name": c.get("name"), "arguments": c.get("arguments") or c.get("args") or {}} for c in items or []]

    messages = [
        LlmMessageView(role=m.get("role", "user"), text=(m.get("content") or "")[:LLM_TEXT_LIMIT],
                       tool_calls=calls(m.get("tool_calls")))
        for m in entry.get("messages", [])
    ]  # fmt: skip
    response = entry.get("response") or {}
    seen = " ".join([*(m.text for m in messages), response.get("text") or ""])
    return LlmExchange(
        event_id=f"{trace_id}:llm:{index}",
        ts=entry.get("ts") or datetime.now(UTC).isoformat(),
        model=entry.get("model") or "",
        purpose=entry.get("purpose") or "",
        messages=messages,
        tools=list(entry.get("tools") or []),
        response_text=response.get("text"),
        response_tool_calls=calls(response.get("tool_calls")),
        tokens_in=entry.get("tokens_in"),
        tokens_out=entry.get("tokens_out"),
        cost_usd=entry.get("cost_usd"),
        labels_used=sorted(set(LLM_LABEL_RE.findall(seen))),
    ).model_dump(mode="json")


@router.get("/traces/{trace_id}/llm")
async def trace_llm(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    """«Что видела модель»: обезличенные запросы к модели и её ответы."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    state = request.app.state.agent.store.owned_turn(trace_id, ident.client_id)
    if state is None:
        return _not_found()
    return [llm_exchange(trace_id, i, entry) for i, entry in enumerate(state.llm, start=1)]


async def _registry_checks(svc, ident, document_id: str):
    """Документ подготовлен не в чате: помощник его не проверял, но получателя по реестрам показать может и должен —
    данные те же, модель не нужна (круг проверяющих 3, С15). Чужой документ банк не отдаст: пропуск — этого человека."""
    from apps.agent.tools.payee import stored_document_checks

    gw = svc.connector.gateway(ident.access_token, channel="agent", bank=ident.bank or None)
    try:
        doc = await gw.get_document(document_id)
    except BankError:
        return _not_found()
    checks = await stored_document_checks(gw, svc.orchestrator.payee_registry, doc, svc.settings)
    if not checks:
        return _not_found()
    return DocumentChecks(document_id=doc.id, fingerprint=doc.fingerprint, checks=checks).model_dump(mode="json")


@router.get("/documents/{document_id}/checks")
async def document_checks(document_id: str, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    rec = svc.store.document(document_id)
    if rec is None:
        return await _registry_checks(svc, ident, document_id)
    if rec.owner != ident.client_id:
        return _not_found()
    checks = rec.checks.model_copy(deep=True)
    try:
        gw = svc.connector.gateway(ident.access_token, channel="agent", bank=ident.bank or None)
        doc = await gw.get_document(document_id)
        checks.stale = doc.fingerprint != checks.fingerprint
        await repeats.refresh(gw, checks.checks, rec.twins)  # похожий черновик с тех пор могли отменить
    except BankError:
        pass
    return checks.model_dump(mode="json")


@router.get("/capabilities")
async def capabilities(request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    bank = ident.bank or None
    caps = await svc.connector.capabilities(svc.connector.gateway(ident.access_token, channel="agent", bank=bank), bank)
    return {
        # available — умеет ли операцию банк, в который вошёл человек: это говорит переходник, а не ядро
        "operations": [
            {**o.model_dump(mode="json"), "available": bank_caps.available(caps, o.name)}
            for o in svc.registry.list_operations()
        ],
        # чат в интернет-банке и внешняя программа по MCP (apps/mcp): оба идут через одно ядро
        "channels": ["web", "mcp"],
        "banks": [
            {"id": b, "name": svc.connector.display_name(b), "active": b == svc.connector.pick(ident.bank or None)}
            for b in svc.connector.banks
        ],
        "models": [{"id": contour.provider_for(svc.settings, bank, svc.orchestrator.provider,
                                               svc.orchestrator.fallback)[0].name, "active": True}],  # fmt: skip
    }

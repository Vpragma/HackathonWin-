"""Банк А — HTTP-сервис по контракту `apps/common/CONTRACTS.md`, раздел 5.

`create_app(settings=None, clock=None)` собирает сервис без глобального состояния: тесты поднимают его
в процессе через TestClient. Рабочие маршруты — под `/v1/`, служебные — под `/_service/`, `/health` — в корне.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from apps.common import bank as c
from apps.common import bank_caps as cc
from apps.common import bank_money as mm
from apps.common import bank_wave2 as w
from apps.common.bank import BankError, BankErrorCode, PaymentDraftInput, canonical_json
from apps.common.clock import Clock, FixedClock
from apps.common.iso20022 import pain001
from apps.common.money import Currency
from apps.common import crypto
from apps.common.settings import Settings, get_settings, is_testing
from apps.mockbank import guests, money, views
from apps.mockbank.core import FAULT_TYPES, FIRED, WRITE_OPERATIONS, BankCore, Session
from apps.mockbank.logins import install_logins
from apps.mockbank.store import Store

E = BankErrorCode


# --- тела запросов ----------------------------------------------------------------------------------------
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftPatch(Strict):
    expected_fingerprint: str
    from_account_id: str | None = None
    counterparty_id: str | None = None
    amount: Decimal | None = Field(default=None, gt=0)
    currency: Currency | None = None
    purpose: str | None = Field(default=None, min_length=1, max_length=210)
    purpose_code: str | None = None
    invoice_id: str | None = None
    obligation_id: str | None = None
    execute_on: date | None = None
    urgent: bool | None = None


class CancelBody(Strict):
    reason: str | None = Field(default=None, max_length=200)


class CodeRequest(Strict):
    fingerprint: str


class SignRequest(Strict):
    fingerprint: str
    challenge_id: str | None = None
    code: str | None = Field(default=None, max_length=12)


class FlagRequest(Strict):
    flag: Literal["suspicious_content"] = "suspicious_content"


class FraudHoldRequest(Strict):
    """Признаки обмана, которые нашёл код помощника (docs/15, раздел 5). Пауза только ставится — снять её нельзя."""

    signals: list[Annotated[str, Field(pattern=r"^[a-z_]{2,32}$")]] = Field(min_length=1, max_length=12)


class PhoneLink(Strict):
    """Привязка Telegram как телефона клиента: номер чата, который бот получил по одноразовому коду."""

    chat_id: int


class StandParticipant(Strict):
    """Участник стенда — порядковый номер; имён и номеров из Telegram банк не получает."""

    n: int = Field(ge=1, le=999)


class GuestsSwitch(Strict):
    open: bool


class JournalAnchor(Strict):
    seq: int = Field(ge=0)
    hash: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{8}){7}$")
    count: int = Field(ge=0)
    at: str = Field(max_length=40)


class FraudAckRequest(Strict):
    """Ответ человека на вопрос «Вам кто-то говорит, что делать?» — только из интернет-банка, пропуском «подпись»."""

    answer: Literal["nobody", "someone"]


class ResetRequest(Strict):
    today: date | None = None
    seed: int = 42
    overlay: Literal["attacks"] | None = None


class FaultRequest(Strict):
    type: str
    mode: Literal["once", "always"] = "once"
    at: str | None = None
    operation: str | None = None
    client: Literal["main", "second"] | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class DocumentIds(Strict):
    ids: list[str] = Field(default_factory=list, max_length=200)


class HoldDecision(Strict):
    action: Literal["release", "reject"]


class TamperRequest(Strict):
    amount: Decimal | None = Field(default=None, gt=0)
    payee_iban: str | None = Field(default=None, max_length=40)


class ClockRequest(Strict):
    now: datetime | None = None
    advance_seconds: float | None = None


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


def page[T](items: list[T], limit: int, cursor: str | None) -> Page[T]:
    start = int(cursor) if cursor and cursor.isdigit() else 0
    chunk = items[start : start + limit]
    nxt = str(start + limit) if start + limit < len(items) else None
    return Page[T](items=chunk, next_cursor=nxt)


# --- сборка сервиса -----------------------------------------------------------------------------------------
def create_app(settings: Settings | None = None, clock: Clock | None = None, *, db_path: str | Path | None = None,
               service_key: str | None = None, processing_delay_ms: int | None = None,
               today: date | None = None, variant: str | None = None) -> FastAPI:  # fmt: skip
    settings = settings or get_settings()
    clock = clock or settings.make_clock()
    if db_path is None:
        db_path = settings.service_data_dir("mockbank") / "mockbank.sqlite"
    # Ключа нет — служебные точки закрыты (Р-37): ни сброса, ни пульта сбоев снаружи.
    service_key = service_key or settings.service_key
    delay = settings.bank_processing_delay_ms if processing_delay_ms is None else processing_delay_ms
    journal_path = None if str(db_path) == ":memory:" else Path(db_path).with_name("journal.jsonl")

    store = Store(db_path, box=crypto.box(settings))  # на сервере сайта без ключа шифрования банк не стартует
    core = BankCore(store, clock, bank_name=settings.bank_name, processing_delay_ms=delay, variant=variant,
                    fraud_pause_s=settings.fraud_pause_s)  # fmt: skip
    if today is not None:
        core.reset(today)
    else:
        core.open()

    app = FastAPI(
        title=f"{settings.bank_name} — API для бизнеса (имитация)",
        version="1.0",
        description="Имитация банка А: счета, выписка, контрагенты, счета на оплату, документы и подпись. "
        "Все данные вымышлены.",
    )
    app.state.core = core
    # Код подписи — на привязанный телефон (Telegram), если у банка есть токен бота; в тестах — никогда в сеть.
    if settings.telegram_token is not None and settings.telegram_token.get_secret_value() and not is_testing():
        from apps.mockbank.phone import telegram_sender

        core.phone_sender = telegram_sender(settings.telegram_token.get_secret_value())
    app.state.store = store

    # --- ошибки в одном формате -----------------------------------------------------------------------------
    @app.exception_handler(BankError)
    async def _bank_error(request: Request, exc: BankError) -> JSONResponse:
        request.state.error_code = exc.code.value
        headers = {"Retry-After": "5"} if exc.code is E.BANK_UNAVAILABLE else None
        return JSONResponse(exc.to_wire(), status_code=exc.http_status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = [str(x) for x in first.get("loc", ()) if x not in ("body", "query", "path", "header")]
        kind = first.get("type", "")
        reason = {"missing": "required", "extra_forbidden": "unexpected_field"}.get(kind, "format")
        brief = [{"loc": [str(x) for x in e.get("loc", ())], "type": e.get("type")} for e in errors[:5]]
        err = BankError(
            E.INVALID_REQUISITES,
            "Запрос не по схеме",
            field=".".join(loc) or None,
            details={"reason": reason, "errors": brief},
        )
        request.state.error_code = err.code.value
        return JSONResponse(err.to_wire(), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = E.NOT_FOUND if exc.status_code == 404 else E.ACCESS_DENIED
        err = BankError(code, "Нет такого маршрута" if exc.status_code == 404 else str(exc.detail),
                        details={"entity": "route"} if code is E.NOT_FOUND else {})  # fmt: skip
        return JSONResponse(err.to_wire(), status_code=exc.status_code)

    # --- журнал банка и задержка по пульту ------------------------------------------------------------------
    def service_key_ok(request: Request) -> bool:
        if not service_key:
            return False
        given = request.headers.get(c.HEADER_SERVICE_KEY, "")
        return hmac.compare_digest(given.encode(), service_key.encode())

    def service_denied() -> JSONResponse:
        if not service_key:
            err = BankError(E.NOT_FOUND, "Нет такого маршрута", details={"entity": "route"})
            return JSONResponse(err.to_wire(), status_code=404)
        return JSONResponse(BankError(E.ACCESS_DENIED, "Нужен служебный ключ").to_wire(), status_code=403)

    @app.middleware("http")
    async def _journal(request: Request, call_next: Callable) -> Response:
        started = time.perf_counter()
        fired: list[dict[str, Any]] = []
        FIRED.set(fired)
        if request.url.path.startswith("/_service") and not service_key_ok(request):
            # Ключ проверяется до разбора тела: без ключа служебные точки ничего не рассказывают о себе.
            response = service_denied()
            request.state.error_code = "ACCESS_DENIED" if service_key else "NOT_FOUND"
        else:
            response = await call_next(request)
        delay_s = getattr(request.state, "delay_s", 0)
        if delay_s:
            await asyncio.sleep(delay_s)
        trace = request.headers.get(c.HEADER_TRACE)
        if trace:
            response.headers[c.HEADER_TRACE] = trace
        if journal_path is not None:
            record = {
                "ts": core.now().isoformat(),
                "trace_id": trace,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "code": getattr(request.state, "error_code", None),
                "client": getattr(request.state, "client_id", None),
                "faults": [{"type": f["type"], "at": f["at"], "operation": f["operation"]} for f in fired] or None,
                "ms": round((time.perf_counter() - started) * 1000, 1),
            }
            try:
                with journal_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError:
                pass  # журнал не должен ронять банк
        return response

    # --- пропуска и начало запроса ----------------------------------------------------------------------------
    def bearer(request: Request) -> str | None:
        raw = request.headers.get(c.HEADER_AUTH, "")
        return raw[7:].strip() if raw.lower().startswith("bearer ") else None

    def begin(request: Request, operation: str, *needs: str) -> Session:
        """Проверить пропуск (любое из прав `needs`), продвинуть документы, применить сбои уровня запроса."""
        token = bearer(request)
        sess: Session | None = None
        last: BankError | None = None
        for need in needs:
            try:
                sess = core.authenticate(token, need)
                break
            except BankError as exc:
                last = exc
        if sess is None:
            assert last is not None
            raise last
        request.state.client_id = sess.client_id
        # следящая задача бота (15.3) — не действие человека: гостя не продлевает и сбой «один раз» с пульта не тратит
        watching = request.headers.get(c.HEADER_CHANNEL, "") == "notify"
        if settings.is_public and not watching:
            guests.seen(core, sess, timedelta(hours=settings.guest_ttl_h))
        core.tick()
        fault = None if watching else core.request_fault(operation, core.client(sess.client_id).profile)
        if fault is not None:
            request.state.fault = fault.type
            if fault.type == "unavailable":
                raise BankError(E.BANK_UNAVAILABLE, fault.params.get("message") or "Банк временно недоступен")
            if fault.type == "status_unknown":
                raise BankError(E.STATUS_UNKNOWN, fault.params.get("message") or "Статус документа временно неизвестен")
            if fault.type == "delay":
                delay_s = float(fault.params.get("delay_ms", 8000)) / 1000
                if operation in WRITE_OPERATIONS and not fault.params.get("commit"):
                    # Банк «завис» и ничего не сделал: ответа нет, документа нет.
                    time.sleep(delay_s)
                    raise BankError(E.BANK_UNAVAILABLE, "Банк не ответил вовремя")
                request.state.delay_s = delay_s  # запись выполняется, а ответ опаздывает
        return sess

    def profile_of(sess: Session) -> str:
        return core.client(sess.client_id).profile

    def idempotent(request: Request, sess: Session, body: Any, run: Callable[[], tuple[int, BaseModel]]) -> Response:
        key = request.headers.get(c.HEADER_IDEMPOTENCY, "").strip()
        if not key or len(key) > 200:
            raise BankError(E.INVALID_REQUISITES, "Нужен заголовок Idempotency-Key", field=c.HEADER_IDEMPOTENCY,
                            details={"reason": "required" if not key else "format"})  # fmt: skip
        body_hash = hashlib.sha256(f"{request.method} {request.url.path} {canonical_json(body)}".encode()).hexdigest()
        rec = core.idem_get(sess.client_id, key)
        if rec is not None:
            if rec.body_hash == body_hash:
                return Response(rec.response, status_code=rec.status_code, media_type="application/json",
                                headers={"Idempotent-Replay": "true"})  # fmt: skip
            try:
                prev = json.loads(rec.response)
            except ValueError:
                prev = {}
            raise BankError(E.ALREADY_PROCESSED, "Этот ключ идемпотентности уже использован для другого запроса",
                            details={"document_id": prev.get("document_id") or prev.get("id"),
                                     "status": prev.get("status"), "reason": "idempotency_conflict"})  # fmt: skip
        status, model = run()
        text = model.model_dump_json()
        core.idem_put(sess.client_id, key, request.method, request.url.path, body_hash, status, text)
        return Response(text, status_code=status, media_type="application/json")

    def channel(request: Request) -> str:
        value = (request.headers.get(c.HEADER_CHANNEL) or "web").strip().lower()
        return value if value in ("agent", "web", "mcp", "telegram") else "web"

    def money_param(value: str | None, name: str) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return Decimal(value.replace(",", "."))
        except InvalidOperation as exc:
            raise BankError(E.INVALID_REQUISITES, "Сумма не по формату", field=name,
                            details={"reason": "format"}) from exc  # fmt: skip

    # --- служебное ---------------------------------------------------------------------------------------------
    @app.get("/health", tags=["service"])
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "mockbank", "today": core.today.isoformat()}

    def service(request: Request) -> None:
        if not service_key_ok(request):  # вторая линия: middleware уже проверил ключ до разбора тела
            raise BankError(E.ACCESS_DENIED, "Нужен служебный ключ")

    @app.post("/_service/reset", tags=["service"])
    def svc_reset(request: Request, body: ResetRequest | None = Body(default=None)) -> dict[str, Any]:
        service(request)
        body = body or ResetRequest()
        data = core.reset(body.today, body.seed, body.overlay)
        return {"status": "ok", "today": data.today.isoformat(), "seed": data.seed, "overlay": body.overlay,
                "labels": len(data.labels)}  # fmt: skip

    # --- стенд для жюри (docs/15, раздел 1): свой учебный ИП у каждого участника ---------------------------
    @app.post("/_service/stand/participants", tags=["service"])
    def svc_stand_participant(request: Request, body: StandParticipant) -> dict[str, Any]:
        """Завести «Участника N» (копия главного учебного ИП) и выдать пропуск чтения и черновиков — без подписи."""
        service(request)
        from apps.mockbank import stand

        client = stand.add_participant(core, body.n)
        _, tokens, expires = core.login_client(client.id)
        return {"client_id": client.id, "name": client.display_name, "access_token": tokens["access"],
                "expires_at": expires.isoformat()}  # fmt: skip

    @app.get("/_service/stand/stats", tags=["service"])
    def svc_stand_stats(request: Request) -> dict[str, Any]:
        service(request)
        from apps.mockbank import stand

        return stand.stats(core)

    @app.get("/_service/signatures", tags=["service"])
    def svc_signatures(request: Request) -> dict[str, int]:
        """«Денег ушло без подписи» — для пульта: по документам всех клиентов, а не только стенда."""
        service(request)
        from apps.mockbank import stand

        core.tick()
        return stand.signatures(core)

    @app.delete("/_service/stand", tags=["service"])
    def svc_stand_reset(request: Request) -> dict[str, Any]:
        service(request)
        from apps.mockbank import stand

        return {"removed": stand.remove_all(core)}

    @app.post("/_service/process", tags=["service"])
    def svc_process(request: Request) -> dict[str, Any]:
        service(request)
        core.tick(force=True)
        return {"status": "ok"}

    @app.get("/_service/labels", tags=["service"])
    def svc_labels(request: Request) -> dict[str, str]:
        service(request)
        return dict(core.data.labels)

    @app.get("/_service/state", tags=["service"])
    def svc_state(request: Request) -> dict[str, Any]:
        """Сводка для пульта: время банка, день сброса, включённые сбои, документы на проверке и на подписи."""
        service(request)
        from apps.mockbank import codec

        core.tick()
        with core.lock:
            docs = core.data.documents
            return {
                "today": core.data.today.isoformat(),
                "now": core.now().isoformat(),
                "clock": "frozen" if isinstance(core.clock, FixedClock) else "system",
                "seed": core.data.seed,
                "overlays": core.data.overlays,
                "faults": [codec.to_jsonable(f) for f in core.rt["faults"]],
                "on_hold": [{"id": d.id, "number": str(d.number), "amount": f"{d.amount:.2f}"}
                            for d in docs if d.status == "ACCEPTED" and d.details.get("hold")],
                "awaiting_signature": [{"id": d.id, "number": str(d.number), "amount": f"{d.amount:.2f}",
                                        "client": core.client(d.client_id).profile}
                                       for d in docs if d.status == "AWAITING_SIGNATURE"],
                "documents": len(docs),
                "transactions": len(core.data.transactions),
            }  # fmt: skip

    @app.get("/_service/clients", tags=["service"])
    def svc_clients(request: Request) -> dict[str, Any]:
        """Учебные клиенты банка — для раздела «Клиенты» пульта: номер, имя для показа, профиль. Без УНП и счетов."""
        service(request)
        with core.lock:
            return {"items": [{"id": c.id, "name": c.display_name, "profile": c.profile} for c in core.data.clients]}

    @app.get("/_service/guests", tags=["service"])
    def svc_guests(request: Request) -> dict[str, Any]:
        """Вход гостей сайта (docs/21): открыт ли и сколько гостей сейчас."""
        service(request)
        return {"public": settings.is_public, "open": guests.is_open(core, settings.guests_open),
                "count": len(guests.ids(core)), "limit": settings.guests_max}  # fmt: skip

    @app.post("/_service/guests", tags=["service"])
    def svc_guests_switch(request: Request, body: GuestsSwitch) -> dict[str, Any]:
        """Открыть или закрыть вход гостей. Закрыли — вошедшие выходят сразу."""
        service(request)
        gone = guests.set_open(core, body.open)
        return {"open": body.open, "count": len(guests.ids(core)), "limit": settings.guests_max, "out": gone}

    @app.post("/_service/journal-anchors", tags=["service"])
    def svc_journal_anchor(request: Request, body: JournalAnchor) -> dict[str, Any]:
        """Якорь журнала помощника (docs/15, раздел 3): последний отпечаток, число записей, время — в базе банка."""
        service(request)
        core.store.set_meta("journal_anchor", body.model_dump_json())
        return {"status": "ok"}

    @app.get("/_service/journal-anchors/latest", tags=["service"])
    def svc_journal_anchor_latest(request: Request) -> dict[str, Any]:
        service(request)
        raw = core.store.meta().get("journal_anchor")
        return json.loads(raw) if raw else {}

    @app.post("/_service/documents/status", tags=["service"])
    def svc_document_status(request: Request, body: DocumentIds) -> dict[str, Any]:
        """В каком состоянии документы, которые подготовил помощник, — для пульта. Ни сумм, ни имён: номер и статус."""
        service(request)
        core.tick()
        wanted = set(body.ids)
        with core.lock:
            docs = [d for d in core.data.documents if d.id in wanted]
            return {"items": [
                {"id": d.id, "number": str(d.number), "status": d.status,
                 "at": (d.status_history[-1].at if d.status_history else d.updated_at).isoformat()} for d in docs
            ]}  # fmt: skip

    @app.post("/_service/documents/{document_id}/hold", tags=["service"])
    def svc_hold(request: Request, document_id: str, body: HoldDecision) -> dict[str, Any]:
        service(request)
        doc = core.resolve_hold(document_id, body.action)
        with core.lock:
            return {"status": "ok", "document": views.document(core, doc).model_dump(mode="json")}

    @app.post("/_service/documents/{document_id}/tamper", tags=["service"])
    def svc_tamper(request: Request, document_id: str, body: TamperRequest) -> dict[str, Any]:
        service(request)
        try:
            return core.tamper(document_id, amount=body.amount, payee_iban=body.payee_iban)
        except ValueError as exc:
            raise BankError(
                E.INVALID_REQUISITES,
                str(exc),
                field="amount" if body.amount else "payee_iban",
                details={"reason": "format"},
            ) from exc

    @app.post("/_service/fixtures", tags=["service"])
    def svc_fixtures(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        service(request)
        try:
            counts = core.load_fixtures(payload)
        except (ValueError, TypeError, KeyError) as exc:
            raise BankError(
                E.INVALID_REQUISITES, f"Фикстура не по формату: {exc}", details={"reason": "format"}
            ) from exc
        return {"status": "ok", "loaded": counts}

    @app.get("/_service/faults", tags=["service"])
    def svc_faults(request: Request) -> dict[str, Any]:
        service(request)
        from apps.mockbank import codec

        return {"items": [codec.to_jsonable(f) for f in core.rt["faults"]], "types": {k: list(v) for k, v in
                                                                                    FAULT_TYPES.items()}}  # fmt: skip

    @app.post("/_service/faults", tags=["service"], status_code=201)
    def svc_add_fault(request: Request, body: FaultRequest) -> dict[str, Any]:
        service(request)
        from apps.mockbank import codec

        try:
            fault = core.add_fault(body.type, body.mode, body.at, body.operation, body.client, body.params)
        except ValueError as exc:
            raise BankError(E.INVALID_REQUISITES, str(exc), field="type", details={"reason": "format"}) from exc
        return codec.to_jsonable(fault)

    @app.delete("/_service/faults", tags=["service"])
    def svc_clear_faults(request: Request) -> dict[str, Any]:
        service(request)
        return {"status": "ok", "removed": core.clear_faults()}

    @app.delete("/_service/faults/{fault_id}", tags=["service"])
    def svc_clear_fault(request: Request, fault_id: str) -> dict[str, Any]:
        service(request)
        return {"status": "ok", "removed": core.clear_faults(fault_id)}

    @app.post("/_service/clock", tags=["service"])
    def svc_clock(request: Request, body: ClockRequest) -> dict[str, Any]:
        service(request)
        if not isinstance(core.clock, FixedClock):
            raise BankError(E.ACCESS_DENIED, "Часы двигаются только в режиме замороженного времени (HW_FROZEN_NOW)")
        if body.now is not None:
            core.clock.set(body.now)
        if body.advance_seconds:
            core.clock.advance(seconds=body.advance_seconds)
        core.tick()
        return {"now": core.now().isoformat()}

    # --- вход ---------------------------------------------------------------------------------------------------
    app.state.gate = install_logins(app, core, settings)

    @app.post("/v1/auth/logout", status_code=204, tags=["auth"])
    def logout(request: Request) -> Response:
        sess = begin(request, "logout", "read", "sign", "phone")
        core.logout(sess)
        return Response(status_code=204)

    # --- чтение -------------------------------------------------------------------------------------------------
    @app.get("/v1/client", response_model=c.ClientProfile, name="get_profile", tags=["read"])
    def get_profile(request: Request) -> c.ClientProfile:
        sess = begin(request, "get_profile", "read")
        return views.client_profile(core.client(sess.client_id))

    @app.get("/v1/capabilities", response_model=cc.BankCapabilities, name="get_capabilities", tags=["read"])
    def get_capabilities(request: Request) -> cc.BankCapabilities:
        """Что этот банк умеет и чего в нём нет: справочник банка, а не данные клиента. Пульт сбоев его не трогает —
        помощник спрашивает его до хода, и сбой «один раз» предназначен не ему."""
        sess = core.authenticate(bearer(request), "read")
        request.state.client_id = sess.client_id
        with core.lock:
            return views.capabilities(core, sess.client_id)

    @app.get("/v1/overdraft", response_model=cc.Overdraft, name="get_overdraft", tags=["read"])
    def get_overdraft(request: Request) -> cc.Overdraft:
        sess = begin(request, "get_overdraft", "read")
        with core.lock:
            return views.overdraft(core, money.main_account(core, sess.client_id))

    @app.get("/v1/accounts", response_model=Page[c.Account], name="list_accounts", tags=["read"])
    def list_accounts(request: Request) -> Page[c.Account]:
        sess = begin(request, "list_accounts", "read")
        with core.lock:
            accs = [a for a in core.data.accounts if a.client_id == sess.client_id and a.kind != "personal_card"]
            return Page[c.Account](items=[views.account(core, a) for a in accs])

    @app.get("/v1/accounts/{account_id}/balance", response_model=c.Balance, name="get_balance", tags=["read"])
    def get_balance(request: Request, account_id: str) -> c.Balance:
        sess = begin(request, "get_balance", "read")
        with core.lock:
            return views.balance(core, core.account(sess.client_id, account_id))

    @app.get("/v1/accounts/{account_id}/transactions", response_model=Page[c.Transaction], name="list_transactions",
             tags=["read"])  # fmt: skip
    def list_transactions(request: Request, account_id: str, date_from: date | None = None, date_to: date | None = None,
                          q: str | None = None, direction: Literal["debit", "credit"] | None = None,
                          counterparty_id: str | None = None, amount_min: str | None = None,
                          amount_max: str | None = None, limit: int = 200, cursor: str | None = None,
                          category: str | None = None) -> Page[c.Transaction]:  # fmt: skip
        sess = begin(request, "list_transactions_by_category" if category else "list_transactions", "read")
        if category and category not in w.TRANSACTION_CATEGORIES:
            raise BankError(E.INVALID_REQUISITES, "Неизвестная категория", field="category",
                            details={"reason": "format", "allowed": list(w.TRANSACTION_CATEGORIES)})  # fmt: skip
        date_to = date_to or core.today
        date_from = date_from or (date_to - timedelta(days=30))
        rows = core.transactions(sess.client_id, account_id, date_from, date_to, query=q, direction=direction,
                                 counterparty_id=counterparty_id, amount_min=money_param(amount_min, "amount_min"),
                                 amount_max=money_param(amount_max, "amount_max"))  # fmt: skip
        if category:
            rows = [t for t in rows if t.category == category]
        return page([views.transaction(t) for t in rows], max(1, min(limit, 1000)), cursor)

    @app.get("/v1/counterparties", response_model=Page[c.CounterpartyMatch], name="search_counterparties",
             tags=["read"])  # fmt: skip
    def search_counterparties(request: Request, q: str | None = None, limit: int = 5) -> Page[c.CounterpartyMatch]:
        sess = begin(request, "search_counterparties", "read")
        with core.lock:
            if q and q.strip():
                found = core.search_counterparties(sess.client_id, q, limit)
            else:
                cps = sorted((x for x in core.data.counterparties if x.client_id == sess.client_id),
                             key=lambda x: x.name)  # fmt: skip
                found = [(x, 1.0, "name") for x in cps[: max(1, min(limit, 100))]]
            items = [c.CounterpartyMatch(counterparty=views.counterparty(core, cp), score=score, matched_by=by)
                     for cp, score, by in found]  # fmt: skip
            return Page[c.CounterpartyMatch](items=items)

    @app.get("/v1/counterparties/{counterparty_id}", response_model=c.Counterparty, name="get_counterparty",
             tags=["read"])  # fmt: skip
    def get_counterparty(request: Request, counterparty_id: str) -> c.Counterparty:
        sess = begin(request, "get_counterparty", "read")
        with core.lock:
            return views.counterparty(core, core.counterparty(sess.client_id, counterparty_id))

    @app.get("/v1/invoices", response_model=Page[c.Invoice], name="list_invoices", tags=["read"])
    def list_invoices(request: Request, direction: Literal["incoming", "outgoing"] | None = None,
                      status: Literal["unpaid", "partially_paid", "paid", "overdue", "cancelled"] | None = None,
                      due_before: date | None = None,
                      counterparty_id: str | None = None) -> Page[c.Invoice]:  # fmt: skip
        sess = begin(request, "list_invoices", "read")
        rows = core.invoices(sess.client_id, direction=direction, status=status, due_before=due_before,
                             counterparty_id=counterparty_id)  # fmt: skip
        with core.lock:
            return Page[c.Invoice](items=[views.invoice(core, i) for i in rows])

    @app.get("/v1/invoices/{invoice_id}", response_model=c.Invoice, name="get_invoice", tags=["read"])
    def get_invoice(request: Request, invoice_id: str) -> c.Invoice:
        sess = begin(request, "get_invoice", "read")
        with core.lock:
            return views.invoice(core, core.invoice(sess.client_id, invoice_id))

    @app.post("/v1/invoices/{invoice_id}/flags", response_model=c.Invoice, name="flag_invoice", tags=["draft"])
    def flag_invoice(request: Request, invoice_id: str, body: FlagRequest) -> Response:
        sess = begin(request, "flag_invoice", "draft")

        def run() -> tuple[int, BaseModel]:
            inv = core.flag_invoice(sess.client_id, invoice_id, body.flag)
            with core.lock:
                return 200, views.invoice(core, inv)

        return idempotent(request, sess, {"invoice_id": invoice_id, **body.model_dump(mode="json")}, run)

    @app.get("/v1/obligations", response_model=Page[c.Obligation], name="list_obligations", tags=["read"])
    def list_obligations(request: Request, date_from: date | None = None,
                         date_to: date | None = None) -> Page[c.Obligation]:  # fmt: skip
        sess = begin(request, "list_obligations", "read")
        date_from = date_from or (core.today - timedelta(days=30))
        date_to = date_to or (core.today + timedelta(days=120))
        rows = core.obligations(sess.client_id, date_from, date_to)
        with core.lock:
            return Page[c.Obligation](items=[views.obligation(core, o) for o in rows])

    @app.get("/v1/tariffs", response_model=Page[c.Tariff], name="get_tariffs", tags=["read"])
    def get_tariffs(request: Request) -> Page[c.Tariff]:
        begin(request, "get_tariffs", "read")
        return Page[c.Tariff](items=[c.Tariff(code=t.code, title=t.title, fixed=t.fixed, percent=t.percent,
                                              min_fee=t.min_fee, max_fee=t.max_fee, currency=t.currency)
                                     for t in core.data.tariffs])  # fmt: skip

    @app.get("/v1/limits", response_model=c.Limits, name="get_limits", tags=["read"])
    def get_limits(request: Request, account_id: str | None = None) -> c.Limits:
        sess = begin(request, "get_limits", "read")
        with core.lock:
            if account_id:
                acc = core.account(sess.client_id, account_id)
            else:
                acc = next(a for a in core.data.accounts if a.client_id == sess.client_id and a.is_default)
            lim = core.limit_amounts(sess.client_id)
            return c.Limits(account_id=acc.id, single_payment_max=lim.get("SINGLE_PAYMENT"),
                            daily_max=lim.get("DAILY_OUTGOING"), daily_used=core.limit_used(sess.client_id, "daily"),
                            monthly_max=lim.get("MONTHLY_OUTGOING"),
                            monthly_used=core.limit_used(sess.client_id, "monthly"))  # fmt: skip

    @app.get("/v1/fx-rates", response_model=Page[c.FxRate], name="get_fx_rates", tags=["read"])
    def get_fx_rates(request: Request) -> Page[c.FxRate]:
        begin(request, "get_fx_rates", "read")
        as_of = views.fx_as_of(core)
        return Page[c.FxRate](items=[c.FxRate(currency=r.currency, buy=r.buy, sell=r.sell, as_of=as_of)
                                     for r in core.data.fx_rates])  # fmt: skip

    @app.post("/v1/payments/precheck", response_model=c.Precheck, name="precheck_payment", tags=["read"])
    def precheck_payment(request: Request, draft: PaymentDraftInput) -> c.Precheck:
        sess = begin(request, "precheck_payment", "read")
        result = core.precheck(sess.client_id, draft, fault_client=profile_of(sess))
        result["limits"] = [c.LimitState(**x) for x in result["limits"]]
        return c.Precheck(**result)

    # --- документы ----------------------------------------------------------------------------------------------
    @app.get("/v1/documents", response_model=Page[c.Document], name="list_documents", tags=["read"])
    def list_documents(request: Request, status: str | None = None, date_from: date | None = None,
                       date_to: date | None = None, idempotency_key: str | None = None, number: str | None = None,
                       limit: int = 50, cursor: str | None = None,
                       type: str | None = None) -> Page[c.Document]:  # fmt: skip
        sess = begin(request, "list_documents_by_type" if type else "list_documents", "read", "read_document")
        types = {x.strip() for x in type.split(",")} if type else None
        wanted = {s.strip().upper() for s in status.split(",")} if status else None
        if wanted and not wanted <= {s.value for s in c.DocStatus}:
            raise BankError(E.INVALID_REQUISITES, "Неизвестный статус", field="status", details={"reason": "format"})
        with core.lock:
            rows = []
            for d in core.data.documents:
                if d.client_id != sess.client_id:
                    continue
                if wanted and d.status not in wanted:
                    continue
                if date_from and d.created_at.date() < date_from:
                    continue
                if date_to and d.created_at.date() > date_to:
                    continue
                if idempotency_key and d.idempotency_key != idempotency_key:
                    continue
                if types and d.type not in types:
                    continue
                if number and str(d.number) != number.strip().lstrip("№").strip():
                    continue
                rows.append(d)
            rows.sort(key=lambda d: (d.created_at, d.number), reverse=True)
            return page([views.document(core, d) for d in rows], max(1, min(limit, 500)), cursor)

    @app.get("/v1/documents/{document_id}", response_model=c.Document, name="get_document", tags=["read"])
    def get_document(request: Request, document_id: str) -> c.Document:
        sess = begin(request, "get_document", "read", "read_document")
        with core.lock:
            return views.document(core, core.document(sess.client_id, document_id))

    @app.post("/v1/documents", response_model=c.Document, status_code=201, name="create_payment_draft",
              tags=["draft"])  # fmt: skip
    def create_payment_draft(request: Request, draft: PaymentDraftInput) -> Response:
        sess = begin(request, "create_payment_draft", "draft")
        key = request.headers.get(c.HEADER_IDEMPOTENCY, "").strip()

        def run() -> tuple[int, BaseModel]:
            doc = core.create_draft(sess.client_id, draft, channel=channel(request), idempotency_key=key,
                                    trace_id=request.headers.get(c.HEADER_TRACE),
                                    fault_client=profile_of(sess))  # fmt: skip
            with core.lock:
                return 201, views.document(core, doc)

        return idempotent(request, sess, draft.model_dump(mode="json"), run)

    @app.post("/v1/documents/draft", response_model=c.Document, status_code=201, name="create_document",
              tags=["draft"])  # fmt: skip
    def create_document(request: Request, draft: c.DocumentDraftInput) -> Response:
        sess = begin(request, "create_document", "draft")
        key = request.headers.get(c.HEADER_IDEMPOTENCY, "").strip()

        def run() -> tuple[int, BaseModel]:
            doc = core.create_document(sess.client_id, draft, channel=channel(request), idempotency_key=key,
                                       trace_id=request.headers.get(c.HEADER_TRACE),
                                       fault_client=profile_of(sess))  # fmt: skip
            with core.lock:
                return 201, views.document(core, doc)

        return idempotent(request, sess, draft.model_dump(mode="json"), run)

    @app.patch("/v1/documents/{document_id}", response_model=c.Document, name="update_draft", tags=["draft"])
    def update_draft(request: Request, document_id: str, body: DraftPatch) -> Response:
        sess = begin(request, "update_draft", "draft")
        patch = body.model_dump(mode="json", exclude_unset=True)
        expected = patch.pop("expected_fingerprint")

        def run() -> tuple[int, BaseModel]:
            doc = core.update_draft(sess.client_id, document_id, patch, expected, fault_client=profile_of(sess))
            with core.lock:
                return 200, views.document(core, doc)

        return idempotent(request, sess, {"document_id": document_id, **body.model_dump(mode="json")}, run)

    @app.post("/v1/documents/{document_id}/cancel", response_model=c.Document, name="cancel_draft", tags=["draft"])
    def cancel_draft(request: Request, document_id: str, body: CancelBody | None = Body(default=None)) -> Response:
        sess = begin(request, "cancel_draft", "draft")

        def run() -> tuple[int, BaseModel]:
            doc = core.cancel_draft(sess.client_id, document_id)
            with core.lock:
                return 200, views.document(core, doc)

        return idempotent(request, sess, {"document_id": document_id}, run)

    @app.post("/v1/phone/telegram", name="link_phone", tags=["draft"])
    def link_phone(request: Request, body: PhoneLink) -> dict[str, Any]:
        """Телефон клиента для кодов подписи — привязанный чат Telegram (docs/15, раздел 2, пункт 1)."""
        sess = begin(request, "link_phone", "draft")
        core.link_phone(sess.client_id, body.chat_id)
        return {"linked": True}

    @app.delete("/v1/phone/telegram", name="unlink_phone", tags=["draft"])
    def unlink_phone(request: Request) -> dict[str, Any]:
        sess = begin(request, "unlink_phone", "draft")
        return {"unlinked": core.unlink_phone(sess.client_id)}

    @app.post("/v1/codes/void", name="void_codes", tags=["draft"])
    def void_codes(request: Request) -> dict[str, Any]:
        """Код назвали не там (боту, помощнику) — все действующие коды клиента гаснут; нужен новый."""
        sess = begin(request, "void_codes", "draft")
        return {"revoked": core.revoke_client_codes(sess.client_id)}

    @app.post("/v1/documents/{document_id}/fraud-hold", response_model=c.Document, name="hold_for_fraud",
              tags=["draft"])  # fmt: skip
    def hold_for_fraud(request: Request, document_id: str, body: FraudHoldRequest) -> Response:
        sess = begin(request, "hold_for_fraud", "draft")

        def run() -> tuple[int, BaseModel]:
            doc = core.hold_for_fraud(sess.client_id, document_id, list(body.signals))
            with core.lock:
                return 200, views.document(core, doc)

        return idempotent(request, sess, {"document_id": document_id, **body.model_dump(mode="json")}, run)

    @app.post("/v1/documents/{document_id}/fraud-hold/acknowledge", response_model=c.Document,
              name="acknowledge_fraud_hold", tags=["sign"])  # fmt: skip
    def acknowledge_fraud_hold(request: Request, document_id: str, body: FraudAckRequest) -> Response:
        sess = begin(request, "acknowledge_fraud_hold", "sign")

        def run() -> tuple[int, BaseModel]:
            doc = core.acknowledge_fraud_hold(sess, document_id, body.answer)
            with core.lock:
                return 200, views.document(core, doc)

        return idempotent(request, sess, {"document_id": document_id, **body.model_dump(mode="json")}, run)

    @app.post("/v1/documents/{document_id}/signature-code", response_model=c.CodeChallenge,
              name="request_signature_code", tags=["sign"])  # fmt: skip
    def request_signature_code(request: Request, document_id: str, body: CodeRequest) -> Response:
        sess = begin(request, "request_signature_code", "sign")

        def run() -> tuple[int, BaseModel]:
            return 200, views.challenge(core.request_code(sess, document_id, body.fingerprint))

        return idempotent(request, sess, {"document_id": document_id, **body.model_dump(mode="json")}, run)

    @app.post("/v1/documents/{document_id}/sign", response_model=c.Document, name="sign_document", tags=["sign"])
    def sign_document(request: Request, document_id: str, body: SignRequest) -> Response:
        sess = begin(request, "sign_document", "sign")

        def run() -> tuple[int, BaseModel]:
            doc = core.sign(sess, document_id, body.fingerprint, body.challenge_id, body.code,
                            fault_client=profile_of(sess))  # fmt: skip
            with core.lock:
                return 200, views.document(core, doc)

        return idempotent(request, sess, {"document_id": document_id, **body.model_dump(mode="json")}, run)

    # --- вторая волна: чтение (CONTRACTS.md, раздел 9) --------------------------------------------------------
    def own(kind: str, client_id: str) -> list[Any]:
        return [x for x in getattr(core.data, kind) if getattr(x, "client_id", client_id) == client_id]

    @app.get("/v1/cards", response_model=Page[w.Card], name="list_cards", tags=["read"])
    def list_cards(request: Request) -> Page[w.Card]:
        sess = begin(request, "list_cards", "read")
        with core.lock:
            return Page[w.Card](items=[views.card(core, x) for x in own("cards", sess.client_id)])

    @app.get("/v1/employees", response_model=Page[w.Employee], name="list_employees", tags=["read"])
    def list_employees(request: Request) -> Page[w.Employee]:
        sess = begin(request, "list_employees", "read")
        with core.lock:
            return Page[w.Employee](items=[views.employee(x) for x in own("employees", sess.client_id)])

    @app.get("/v1/templates", response_model=Page[w.PaymentTemplate], name="list_templates", tags=["read"])
    def list_templates(request: Request) -> Page[w.PaymentTemplate]:
        sess = begin(request, "list_templates", "read")
        with core.lock:
            return Page[w.PaymentTemplate](items=[views.template(x) for x in own("templates", sess.client_id)])

    @app.get("/v1/schedules", response_model=Page[w.PaymentSchedule], name="list_schedules", tags=["read"])
    def list_schedules(
        request: Request, status: Literal["active", "cancelled", "finished"] | None = None
    ) -> Page[w.PaymentSchedule]:
        sess = begin(request, "list_schedules", "read")
        with core.lock:
            rows = [x for x in own("schedules", sess.client_id) if status is None or x.status == status]
            return Page[w.PaymentSchedule](items=[views.schedule(x) for x in rows])

    @app.get("/v1/deposit-offers", response_model=Page[w.DepositOffer], name="list_deposit_offers", tags=["read"])
    def list_deposit_offers(request: Request) -> Page[w.DepositOffer]:
        begin(request, "list_deposit_offers", "read")
        return Page[w.DepositOffer](items=[views.deposit_offer(x) for x in core.data.deposit_offers])

    @app.get("/v1/deposits", response_model=Page[w.Deposit], name="list_deposits", tags=["read"])
    def list_deposits(request: Request) -> Page[w.Deposit]:
        sess = begin(request, "list_deposits", "read")
        with core.lock:
            return Page[w.Deposit](items=[views.deposit(core, x) for x in own("deposits", sess.client_id)])

    @app.get("/v1/credit-offers", response_model=Page[w.CreditOffer], name="list_credit_offers", tags=["read"])
    def list_credit_offers(request: Request) -> Page[w.CreditOffer]:
        sess = begin(request, "list_credit_offers", "read")
        with core.lock:
            return Page[w.CreditOffer](items=[views.credit_offer(x) for x in own("credit_offers", sess.client_id)])

    @app.get("/v1/acquiring/summary", response_model=w.AcquiringSummary, name="get_acquiring_summary",
             tags=["read"])  # fmt: skip
    def get_acquiring_summary(request: Request, date_from: date | None = None,
                              date_to: date | None = None) -> w.AcquiringSummary:  # fmt: skip
        sess = begin(request, "get_acquiring_summary", "read")
        date_to = date_to or core.today
        date_from = date_from or (date_to - timedelta(days=6))
        if date_from > date_to:
            raise BankError(E.INVALID_REQUISITES, "Начало периода позже конца", field="date_from",
                            details={"reason": "format"})  # fmt: skip
        with core.lock:
            return views.acquiring_summary(core, sess.client_id, date_from, date_to)

    @app.get("/v1/accounts/{account_id}/statement", response_model=w.Statement, name="get_statement", tags=["read"])
    def get_statement(request: Request, account_id: str, date_from: date | None = None,
                      date_to: date | None = None) -> w.Statement:  # fmt: skip
        sess = begin(request, "get_statement", "read")
        date_to = date_to or core.today
        date_from = date_from or date_to.replace(day=1)
        if date_from > date_to:
            raise BankError(E.INVALID_REQUISITES, "Начало периода позже конца", field="date_from",
                            details={"reason": "format"})  # fmt: skip
        with core.lock:
            return views.statement(core, core.account(sess.client_id, account_id), date_from, date_to)

    # --- деньги под контролем (docs/10): отчёты, кредит, карты, файлы ---------------------------------------------
    def period(date_from: date | None, date_to: date | None, default_days: int) -> tuple[date, date]:
        date_to = date_to or core.today
        return date_from or (date_to - timedelta(days=default_days)), date_to

    @app.get("/v1/accounts/{account_id}/statement-report", response_model=mm.StatementReport,
             name="get_statement_report", tags=["read"])  # fmt: skip
    def get_statement_report(request: Request, account_id: str, date_from: date | None = None,
                             date_to: date | None = None, q: str | None = None,
                             direction: Literal["debit", "credit"] | None = None, amount_min: str | None = None,
                             amount_max: str | None = None,
                             counterparty_id: str | None = None,
                             category: str | None = None) -> mm.StatementReport:  # fmt: skip
        sess = begin(request, "get_statement_report", "read")
        date_from, date_to = period(date_from, date_to, 30)
        with core.lock:
            return money.statement(core, sess.client_id, account_id, date_from, date_to, word=q, direction=direction,
                                   amount_min=money_param(amount_min, "amount_min"),
                                   amount_max=money_param(amount_max, "amount_max"),
                                   counterparty_id=counterparty_id, category=category)  # fmt: skip

    @app.get("/v1/accounts/{account_id}/statement-file", name="get_statement_file", tags=["read"])
    def get_statement_file(request: Request, account_id: str, format: Literal["pdf", "csv", "xlsx"] = "pdf",  # noqa: A002
                           date_from: date | None = None, date_to: date | None = None, q: str | None = None,
                           direction: Literal["debit", "credit"] | None = None, amount_min: str | None = None,
                           amount_max: str | None = None, counterparty_id: str | None = None,
                           category: str | None = None) -> Response:  # fmt: skip
        sess = begin(request, "get_statement_report", "read")
        date_from, date_to = period(date_from, date_to, 30)
        with core.lock:
            report = money.statement(core, sess.client_id, account_id, date_from, date_to, word=q,
                                     direction=direction, amount_min=money_param(amount_min, "amount_min"),
                                     amount_max=money_param(amount_max, "amount_max"),
                                     counterparty_id=counterparty_id, category=category)  # fmt: skip
        content, media, name = money.statement_file(report, format)
        return Response(content=content, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})  # fmt: skip

    @app.get("/v1/analytics/spending", response_model=mm.SpendingReport, name="get_spending_report", tags=["read"])
    def get_spending_report(request: Request, date_from: date | None = None, date_to: date | None = None,
                            group_by: Literal["category", "counterparty", "month", "season"] = "category",
                            ) -> mm.SpendingReport:  # fmt: skip
        sess = begin(request, "get_spending_report", "read")
        date_from, date_to = period(date_from, date_to, 30)
        with core.lock:
            return money.spending(core, sess.client_id, date_from, date_to, group_by)

    @app.get("/v1/analytics/trends", response_model=mm.TrendReport, name="get_spending_trends", tags=["read"])
    def get_spending_trends(request: Request, month: date | None = None) -> mm.TrendReport:
        sess = begin(request, "get_spending_trends", "read")
        with core.lock:
            return money.trends(core, sess.client_id, month)

    @app.get("/v1/analytics/monthly", response_model=mm.MonthlyReport, name="get_monthly_flows", tags=["read"])
    def get_monthly_flows(request: Request, date_from: date | None = None,
                          date_to: date | None = None) -> mm.MonthlyReport:  # fmt: skip
        sess = begin(request, "get_monthly_flows", "read")
        date_from, date_to = period(date_from, date_to, 365)
        with core.lock:
            return money.monthly(core, sess.client_id, date_from, date_to)

    @app.get("/v1/analytics/cashback", response_model=mm.CashbackReport, name="get_cashback_report", tags=["read"])
    def get_cashback_report(request: Request, months: int = 6) -> mm.CashbackReport:
        sess = begin(request, "get_cashback_report", "read")
        with core.lock:
            return money.cashback(core, sess.client_id, months)

    @app.get("/v1/analytics/savings", response_model=mm.SavingsReport, name="get_savings_report", tags=["read"])
    def get_savings_report(request: Request) -> mm.SavingsReport:
        sess = begin(request, "get_savings_report", "read")
        with core.lock:
            return money.savings(core, sess.client_id)

    @app.get("/v1/loans", response_model=Page[mm.Loan], name="list_loans", tags=["read"])
    def list_loans(request: Request) -> Page[mm.Loan]:
        sess = begin(request, "list_loans", "read")
        with core.lock:
            return Page[mm.Loan](items=money.loans(core, sess.client_id))

    @app.get("/v1/loans/{loan_id}/early-repayment", response_model=mm.EarlyRepaymentPreview,
             name="preview_early_repayment", tags=["read"])  # fmt: skip
    def preview_early_repayment(
        request: Request, loan_id: str, amount: str, mode: mm.EarlyMode
    ) -> mm.EarlyRepaymentPreview:
        sess = begin(request, "preview_early_repayment", "read")
        value = money_param(amount, "amount")
        if value is None:
            raise BankError(E.INVALID_REQUISITES, "Не указана сумма", field="amount", details={"reason": "required"})
        with core.lock:
            return money.early_preview(core, sess.client_id, loan_id, value, mode)

    @app.get("/v1/loans/{loan_id}/full-repayment", response_model=mm.FullRepaymentQuote,
             name="quote_full_repayment", tags=["read"])  # fmt: skip
    def quote_full_repayment(request: Request, loan_id: str) -> mm.FullRepaymentQuote:
        sess = begin(request, "quote_full_repayment", "read")
        with core.lock:
            return money.full_quote(core, sess.client_id, loan_id)

    @app.get("/v1/card-products", response_model=Page[mm.CardProduct], name="list_card_products", tags=["read"])
    def list_card_products(request: Request) -> Page[mm.CardProduct]:
        begin(request, "list_card_products", "read")
        with core.lock:
            return Page[mm.CardProduct](items=money.card_products(core))

    @app.get("/v1/tariff-plans", response_model=Page[mm.TariffPlanInfo], name="list_tariff_plans", tags=["read"])
    def list_tariff_plans(request: Request) -> Page[mm.TariffPlanInfo]:
        sess = begin(request, "list_tariff_plans", "read")
        with core.lock:
            return Page[mm.TariffPlanInfo](items=money.tariff_plans(core, sess.client_id))

    @app.get("/v1/documents/{document_id}/certificate", name="get_certificate_file", tags=["read"])
    def get_certificate_file(request: Request, document_id: str) -> Response:
        sess = begin(request, "get_document", "read")
        with core.lock:
            content, media, name = money.certificate_file(core, sess.client_id, document_id)
        return Response(content=content, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})  # fmt: skip

    @app.get("/v1/documents/{document_id}/iso20022", name="get_document_iso20022", tags=["read"])
    def get_document_iso20022(request: Request, document_id: str) -> Response:
        """Платёж сообщением ISO 20022 pain.001 (docs/15, раздел 4): только свой документ, документ не меняется,
        кодов подписи в файле нет. Учебная выгрузка — подпись о том, что учтено, в заголовке и в паспорте."""
        sess = begin(request, "get_document", "read")
        with core.lock:
            doc = views.document(core, core.document(sess.client_id, document_id))
        try:
            xml = pain001.build(doc, now=core.now())
        except pain001.NotExportable as exc:
            raise BankError(E.NOT_FOUND, "Этот документ не платёж: в pain.001 не выгружается",
                            details={"entity": "iso20022", "document_id": document_id}) from exc  # fmt: skip
        name = f"pain001-{doc.number}.xml"
        return Response(content=xml, media_type="application/xml",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})  # fmt: skip

    @app.get("/v1/documents/{document_id}/order.pdf", name="get_document_order", tags=["read"])
    def get_document_order(request: Request, document_id: str) -> Response:
        """Платёжное поручение на бумаге (docs/20, часть 2, п. 5): только свой документ, он от печати не меняется."""
        from apps.mockbank import order_pdf
        from apps.mockbank.texts import doc_type_title

        sess = begin(request, "get_document", "read")
        with core.lock:
            doc = views.document(core, core.document(sess.client_id, document_id))
        try:
            title = getattr(core, "doc_title", doc_type_title)("payment_order")  # как бланк называет этот банк
            content = order_pdf.build(doc, bank_name=core.bank_name, bank_bic=core.self_bic(), form_title=title,
                                      now=core.now())  # fmt: skip
        except order_pdf.NotPrintable as exc:
            raise BankError(E.NOT_FOUND, "Этот документ не платёж: бумажной формы у него нет",
                            details={"entity": "order_pdf", "document_id": document_id}) from exc  # fmt: skip
        name = f"payment-order-{doc.number}.pdf"
        return Response(content=content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}"',
                                 "X-Content-Type-Options": "nosniff"})  # fmt: skip

    # --- окно «телефон» -----------------------------------------------------------------------------------------
    @app.get("/v1/phone/messages", response_model=Page[c.PhoneMessage], name="phone_messages", tags=["phone"])
    def phone_messages(request: Request, after: str | None = None) -> Page[c.PhoneMessage]:
        sess = begin(request, "phone_messages", "phone")
        return Page[c.PhoneMessage](items=[views.phone_message(m) for m in core.phone_messages(sess.client_id, after)])

    return app

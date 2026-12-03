"""Имитация API банка из ТЗ: семь запросов `/api/v1/…` точно по описаниям организаторов (`work/tz/text/01…16`).

Тестового стенда организаторы не дали, поэтому стенд — этот. Данные — их файлы как есть (`work/tz/data/`), в код ничего
не зашито: придёт итоговый набор — заменим файлы.

Чего в описании нет, а банку нужно, лежит отдельно и названо «внутренним»:
- `/internal/v1/clients`, `/internal/v1/login` — вход: выбор клиента, три пропуска (чтение и черновики, подпись,
  телефон);
- `/internal/v1/clients/{id}/documents/{documentId}/otp` — выдать одноразовый код (в их API есть только
  `signType: OTP_SMS`);
- `/internal/v1/phone/messages` — «телефон» клиента: туда приходит код;
- `/internal/v1/clients/{id}/documents/{documentId}/hold` — пауза «похоже на обман»: до её конца банк не выдаёт код
  и не принимает подпись;
- `/internal/v1/faults` — учебные сбои «500 / пусто / долго» на каждый из семи запросов: включает сам клиент на экране,
  действуют только на его запросы и сами выключаются через десять минут;
- `/_service/…` — сброс, общие переключатели сбоев и список запросов; только по служебному ключу.

Границу подписи держит пропуск: `…/sign` принимает только пропуск подписи, которого у помощника нет.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
import uuid
from collections import OrderedDict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from apps.common.clock import Clock
from apps.common.settings import ROOT, TZ_DATA_ORIGINAL, TZ_DATA_OWN, Settings, get_settings
from apps.mockbank_tz import tokens
from apps.mockbank_tz.store import ENDPOINTS, FAULT_MODES, ApiError, TzBank, digest

API = "/api/v1"
INTERNAL = "/internal/v1"
TOKEN_TTL = timedelta(hours=4)  # пропуск короче рабочего дня (запись 02.12 08:15, п. 3); выход отзывает его сразу
# пропуск подписи карточку клиента, остаток и справочник не читает — только документ, который подписывает
SCOPE_ACCESS, SCOPE_SIGN, SCOPE_PHONE = "read docs draft", "docs sign", "phone"
REASONS = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 409: "Conflict",
           422: "Unprocessable Entity", 500: "Internal Server Error", 502: "Bad Gateway",
           504: "Gateway Timeout"}  # fmt: skip
BALANCE_CODES = {401: "UNAUTHORIZED", 403: "ACCESS_DENIED", 502: "ABS_UNAVAILABLE", 504: "ABS_TIMEOUT"}
HEADER_SERVICE_KEY = "x-service-key"
VISITOR_RE = re.compile(r"[A-Za-z0-9-]{16,64}")
MAX_BOXES = 300  # копий данных посетителей одновременно


def available(settings: Settings | None = None) -> bool:
    """Есть ли данные организаторов на этом компьютере. На сервере сайта их нет — и банка из ТЗ там нет."""
    return ((settings or get_settings()).tz_data_dir / "clients.json").is_file()


def _is_uuid(value: str | None) -> bool:
    try:
        return bool(value) and str(uuid.UUID(str(value))) == str(value).lower()
    except ValueError:
        return False


def _int(value: str, what: str) -> int:
    if not value.isdigit() or len(value) > 18:
        raise ApiError(400, f"Некорректный формат параметра {what}: нужно число")
    return int(value)


def _day(value: str | None, what: str) -> date | None:
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ApiError(400, f"Невалидная дата {what}: нужен формат YYYY-MM-DD") from exc


def _flag(value: str | None, what: str) -> bool | None:
    if value is None or value == "":
        return None
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise ApiError(400, f"Параметр {what} должен быть true или false")


def create_app(settings: Settings | None = None, clock: Clock | None = None, *, data_dir: Path | None = None,
               service_key: str | None = None, processing_delay_ms: int | None = None,
               secret: bytes | None = None, isolated: bool | None = None) -> FastAPI:  # fmt: skip
    settings = settings or get_settings()
    clock = clock or settings.make_clock()
    delay = settings.bank_processing_delay_ms if processing_delay_ms is None else processing_delay_ms
    start_dir = data_dir or settings.tz_data_dir
    bank = TzBank(start_dir, clock, processing_delay_ms=delay,
                  fraud_pause_s=settings.fraud_pause_s)  # fmt: skip
    # На сайте по ссылке у каждого посетителя своя копия данных: документы, «телефон» и сбои одного другой не видит.
    # Дома и в тестах банк один. Номер копии лежит в пропуске, поэтому чужую копию не назвать.
    apart = settings.is_public if isolated is None else isolated
    seed = TzBank(start_dir, clock) if apart else None
    boxes: OrderedDict[str, TzBank] = OrderedDict()
    last_seen: dict[str, float] = {}
    revoked: dict[str, float] = {}  # пропуска, по которым вышли: номер → до какого времени помнить
    secret = secret or secrets.token_bytes(32)
    service_key = service_key if service_key is not None else settings.service_key
    app = FastAPI(title=f"{settings.bank_tz_name} — API по описанию организаторов (имитация)", version="1.0")
    app.state.bank = bank

    def bank_of(claims: dict[str, Any]) -> TzBank:
        """Данные, с которыми работает этот пропуск: копия посетителя или — без копии — сам банк."""
        box = str(claims.get("box") or "")
        if not box:
            return bank
        now = clock.now().timestamp()
        if box not in boxes:
            if len(boxes) >= MAX_BOXES:
                oldest = next(iter(boxes))
                if now - last_seen[oldest] < settings.guest_ttl_h * 3600:
                    raise ApiError(503, "Сейчас все места для гостей заняты. Попробуйте позже.")
                del boxes[oldest], last_seen[oldest]
            boxes[box] = TzBank(bank.data_dir, clock, processing_delay_ms=delay, fraud_pause_s=settings.fraud_pause_s,
                                ids=bank, seed=seed)  # fmt: skip
        last_seen[box] = now
        boxes.move_to_end(box)
        return boxes[box]

    app.state.bank_of = bank_of

    # --- общее: ошибки, пропуск, заголовки, сбои ------------------------------------------------------------------
    def fail(request: Request, err: ApiError) -> JSONResponse:
        stamp = clock.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if request.url.path.startswith(f"{API}/accounts/"):
            body: dict[str, Any] = {
                "timestamp": clock.now().isoformat(timespec="seconds"),
                "requestId": request.headers.get("x-request-id", ""),
                "error": {"code": err.code or BALANCE_CODES.get(err.status, "ERROR"), "message": err.message},
            }
        else:
            body = {"timestamp": stamp, "status": err.status, "error": REASONS.get(err.status, "Error"),
                    "message": err.message, "path": request.url.path}  # fmt: skip
        return JSONResponse(body, status_code=err.status)

    @app.exception_handler(ApiError)
    async def on_error(request: Request, err: ApiError) -> JSONResponse:
        return fail(request, err)

    @app.middleware("http")
    async def record(request: Request, call_next):  # noqa: ANN001, ANN202
        """Каждый запрос к API — в список банка: метод, путь, X-Request-ID, код ответа, время. Тела и пропуска — нет."""
        started = time.perf_counter()
        response = await call_next(request)
        path = request.url.path
        if path.startswith((API, INTERNAL)):
            rid = request.headers.get("x-request-id", "")
            if rid:
                response.headers["X-Request-ID"] = rid
            raw = request.headers.get("authorization", "")
            seen = tokens.peek(raw[7:].strip())
            bank.requests.append({
                "clientId": str(seen.get("sub") or ""), "box": str(seen.get("box") or ""),
                "at": clock.now().isoformat(timespec="milliseconds"), "method": request.method, "path": path,
                "query": str(request.url.query), "requestId": rid, "status": response.status_code,
                # кто спрашивал: помощник называет себя заголовком X-Channel, приложение человека его не шлёт
                "actor": "assistant" if request.headers.get("x-channel") else "client",
                "ms": round((time.perf_counter() - started) * 1000, 1),
            })  # fmt: skip
        return response

    NO_RESPONSE_AFTER = 15 * 60

    def note_event(claims: dict[str, Any], event: str, actor: str, rid: str, doc_id: int | None = None,
                   amount: str | None = None, payee: str | None = None) -> dict[str, Any]:
        """Событие аудита в журнале действий: кто что подтвердил или отклонил. Кода подписи и паролей здесь нет."""
        cid = int(claims["sub"])
        doc_hash = ""
        if doc_id is not None:
            try:
                doc = bank_of(claims).own(cid, doc_id)
                attrs = {a.get("enumName"): a.get("value") for a in doc.get("attributes", [])}
                amount = amount or attrs.get("COMMON_COLUMNS_AMOUNT")
                payee = payee or attrs.get("COMMON_COLUMNS_CONTRAGENT")
                doc_hash = digest(doc)
            except ApiError:
                pass
        row = {"kind": "event", "event": event, "clientId": str(cid), "box": str(claims.get("box") or ""),
               "at": clock.now().isoformat(timespec="milliseconds"), "requestId": rid, "actor": actor,
               "documentId": doc_id, "amount": amount, "payee": payee, "hash": doc_hash,
               "method": "", "path": "", "status": 0, "ms": 0}  # fmt: skip
        bank.requests.append(row)
        return row

    def who(request: Request, scope: str) -> dict[str, Any]:
        """Чей пропуск и хватает ли у него права. Без `X-Request-ID` запрос не принимается (так в описании)."""
        raw = request.headers.get("authorization", "")
        claims = (
            tokens.read(secret, raw[7:].strip(), clock.now().timestamp()) if raw.lower().startswith("bearer ") else None
        )
        if claims is None or str(claims.get("jti") or "") in revoked:
            raise ApiError(401, "Токен авторизации отсутствует, невалиден или истёк")
        if not _is_uuid(request.headers.get("x-request-id")):
            raise ApiError(400, "Отсутствует обязательный заголовок X-Request-ID (UUID)")
        if scope not in str(claims.get("scope", "")).split():
            raise ApiError(403, "Недостаточно прав доступа для этого запроса")
        return claims

    def same_client(claims: dict[str, Any], client_id: int) -> None:
        bank_of(claims).client(client_id)
        if int(claims.get("sub") or 0) != client_id:
            raise ApiError(403, f"Недостаточно прав доступа к данным клиента id={client_id}")

    def key_of(request: Request) -> str:
        key = request.headers.get("x-idempotency-key")
        if not _is_uuid(key):
            raise ApiError(400, "Отсутствует обязательный заголовок X-Idempotency-Key (UUID)")
        return str(key).lower()

    async def body_of(request: Request) -> dict[str, Any]:
        try:
            body = json.loads(await request.body() or b"null")
        except ValueError as exc:
            raise ApiError(400, "Некорректный синтаксис JSON") from exc
        if not isinstance(body, dict):
            raise ApiError(400, "Тело запроса — объект JSON")
        return body

    async def fault(claims: dict[str, Any], endpoint: str, client_id: int | None = None) -> bool:
        """Сбой, включённый для показа: 500, пустой ответ или задержка. Возвращает «ответить пусто»."""
        found = bank_of(claims).take_fault(endpoint, client_id)
        if found is None:
            return False
        if found["mode"] == "500":
            if endpoint == "balance":
                raise ApiError(502, "АБС недоступна или вернула некорректный ответ")
            raise ApiError(500, "Внутренняя ошибка сервиса или таймаут при обращении к АБС")
        if found["mode"] == "slow":
            await asyncio.sleep(float(found["seconds"]))
            return False
        return True

    # --- семь запросов из описания ----------------------------------------------------------------------------------
    @app.get(API + "/clients/{client_id}")
    async def get_client(client_id: str, request: Request) -> Response:
        claims = who(request, "read")
        cid = _int(client_id, "id")
        same_client(claims, cid)
        empty = await fault(claims, "client", cid)
        found = dict(bank_of(claims).client(cid))
        if empty:
            found["accounts"] = []
        return JSONResponse(found)

    @app.get(API + "/accounts/{account}/balance")
    async def get_balance(account: str, request: Request) -> Response:
        claims = who(request, "read")
        if await fault(claims, "balance", int(claims["sub"])):
            raise ApiError(404, f"Счет {account} не найден", "ACCOUNT_NOT_FOUND")
        return JSONResponse(bank_of(claims).balance(int(claims["sub"]), account))

    @app.get(API + "/clients/{client_id}/counterparties")
    async def get_counterparties(client_id: str, request: Request) -> Response:
        claims = who(request, "read")
        cid = _int(client_id, "id")
        same_client(claims, cid)
        if await fault(claims, "counterparties", cid):
            return JSONResponse([])
        q = request.query_params
        return JSONResponse(bank_of(claims).counterparties(cid, q.get("unp"), q.get("name")))

    @app.get(API + "/clients/{client_id}/documents")
    async def get_documents(client_id: str, request: Request) -> Response:
        claims = who(request, "docs")
        cid = _int(client_id, "id")
        same_client(claims, cid)
        q = request.query_params
        limit = _int(q.get("limit") or "20", "limit")
        offset = _int(q.get("offset") or "0", "offset")
        if not 1 <= limit <= 100:
            raise ApiError(400, "Параметр limit: от 1 до 100")
        status_id = _int(q["statusId"], "statusId") if q.get("statusId") else None
        date_from, date_to = _day(q.get("dateFrom"), "dateFrom"), _day(q.get("dateTo"), "dateTo")
        favorite = _flag(q.get("isFavorite"), "isFavorite")
        if await fault(claims, "documents", cid):
            return JSONResponse([])
        rows = bank_of(claims).list_documents(cid, doc_type=q.get("docType"), status_id=status_id, date_from=date_from,
                                   date_to=date_to, favorite=favorite, limit=limit, offset=offset)  # fmt: skip
        return JSONResponse(rows)

    @app.post(API + "/clients/{client_id}/documents")
    async def create_document(client_id: str, request: Request) -> Response:
        claims = who(request, "draft")
        cid = _int(client_id, "id")
        key = key_of(request)
        same_client(claims, cid)
        body = await body_of(request)
        await fault(claims, "create", cid)
        doc_id = bank_of(claims).create(cid, int(claims.get("uid") or 0), body, key)
        return JSONResponse(
            {"id": doc_id}, status_code=201, headers={"Location": f"{API}/clients/{cid}/documents/{doc_id}"}
        )

    @app.patch(API + "/clients/{client_id}/documents/{document_id}")
    async def fill_document(client_id: str, document_id: str, request: Request) -> Response:
        claims = who(request, "draft")
        cid, did = _int(client_id, "id"), _int(document_id, "documentId")
        same_client(claims, cid)
        body = await body_of(request)
        await fault(claims, "fill", cid)
        return JSONResponse(bank_of(claims).fill(cid, did, body))

    @app.post(API + "/clients/{client_id}/documents/{document_id}/sign")
    async def sign_document(client_id: str, document_id: str, request: Request) -> Response:
        claims = who(request, "sign")  # пропуск «чтение и черновики» здесь не действует: 403
        cid, did = _int(client_id, "id"), _int(document_id, "documentId")
        key = key_of(request)
        same_client(claims, cid)
        body = await body_of(request)
        await fault(claims, "sign", cid)
        signed = bank_of(claims).sign(cid, int(claims.get("uid") or 0), did, body, key)
        note_event(claims, "SIGNED", "client", request.headers.get("x-request-id", ""), did)
        return JSONResponse(signed)

    # --- внутреннее: вход, код подписи, «телефон» -------------------------------------------------------------------
    # своё дополнение: продукты «Вежи» в банке из ТЗ (запись 02.12 12:10) — отдельные точки, точки ТЗ не меняются
    from apps.mockbank_tz import ext

    ext.install(app, API, who, same_client, bank_of, _int)

    @app.get(INTERNAL + "/clients")
    async def clients() -> Response:
        return JSONResponse(bank.client_list())

    @app.post(INTERNAL + "/logout")
    async def logout(request: Request) -> Response:
        """Выход: все три пропуска этого входа (у них один номер) больше не действуют."""
        claims = who(request, "read")
        now = clock.now().timestamp()
        for jti in [j for j, until in revoked.items() if until <= now]:
            del revoked[jti]
        revoked[str(claims.get("jti") or "")] = float(claims.get("exp") or 0)
        return JSONResponse({"out": True})

    @app.post(INTERNAL + "/login")
    async def login(request: Request) -> Response:
        body = await body_of(request)
        cid = body.get("clientId")
        if not isinstance(cid, int) or isinstance(cid, bool):
            raise ApiError(400, "Поле clientId обязательно и должно быть числом")
        client = bank.client(cid)
        expires = clock.now() + TOKEN_TTL
        base = {
            "sub": str(cid),
            "uid": bank.user_id,
            "exp": int(expires.timestamp()),
            "iat": int(clock.now().timestamp()),
            "jti": secrets.token_hex(8),  # каждый вход — свой пропуск, даже если вошли в одну секунду
        }
        if apart:
            # номер посетителя помнит его браузер: выбрал другого клиента — копия та же; без номера — новая
            visitor = body.get("visitor")
            named = isinstance(visitor, str) and VISITOR_RE.fullmatch(visitor)
            base["box"] = hashlib.sha256(visitor.encode()).hexdigest()[:24] if named else secrets.token_hex(12)
            bank_of(base)  # новое место резервируется до выдачи пропусков
        return JSONResponse({
            "accessToken": tokens.issue(secret, {**base, "scope": SCOPE_ACCESS}),
            "signToken": tokens.issue(secret, {**base, "scope": SCOPE_SIGN}),
            "phoneToken": tokens.issue(secret, {**base, "scope": SCOPE_PHONE}),
            "expiresAt": expires.isoformat(), "clientId": cid, "userId": bank.user_id, "name": client.get("name", ""),
        })  # fmt: skip

    @app.post(INTERNAL + "/clients/{client_id}/documents/{document_id}/otp")
    async def send_code(client_id: str, document_id: str, request: Request) -> Response:
        claims = who(request, "sign")
        cid, did = _int(client_id, "id"), _int(document_id, "documentId")
        same_client(claims, cid)
        sent = bank_of(claims).send_code(cid, did)
        # человек нажал «Подписать» на карточке: это его подтверждение реквизитов (код уходит на его телефон)
        note_event(claims, "CONFIRMED", "client", request.headers.get("x-request-id", ""), did)
        return JSONResponse(sent)

    @app.post(INTERNAL + "/clients/{client_id}/documents/{document_id}/hold")
    async def hold_document(client_id: str, document_id: str, request: Request) -> Response:
        """Пауза «похоже на обман»: ставит помощник по признакам обмана, снять её запросом нельзя."""
        claims = who(request, "draft")
        cid, did = _int(client_id, "id"), _int(document_id, "documentId")
        same_client(claims, cid)
        signals = (await body_of(request)).get("signals")
        if not isinstance(signals, list) or not signals:
            raise ApiError(400, "Поле signals обязательно: список признаков")
        return JSONResponse(bank_of(claims).hold(cid, did, signals))

    @app.get(INTERNAL + "/faults")
    async def own_faults(request: Request) -> Response:
        """Учебные сбои этого клиента — для переключателей на экране приложения («500 / пусто / долго»)."""
        claims = who(request, "read")
        return JSONResponse({"endpoints": list(ENDPOINTS), "modes": list(FAULT_MODES),
                             "faults": bank_of(claims).client_faults(int(claims["sub"]))})  # fmt: skip

    @app.put(INTERNAL + "/faults/{endpoint}")
    async def set_own_fault(endpoint: str, request: Request) -> Response:
        """Включить или выключить сбой для своего клиента. Чужому не мешает; сам выключается через десять минут."""
        claims = who(request, "read")
        bank_of(claims).set_client_fault(int(claims["sub"]), endpoint, (await body_of(request)).get("mode"))
        return JSONResponse({"faults": bank_of(claims).client_faults(int(claims["sub"]))})

    @app.get(INTERNAL + "/actions")
    async def actions(request: Request) -> Response:
        """Журнал действий клиента: запросы к API банка от его имени — метод, путь, X-Request-ID, код, время."""
        claims = who(request, "read")
        def mine_of() -> list[dict[str, Any]]:
            return [x for x in bank.requests if x.get("clientId") == str(claims["sub"])
                    and x.get("box", "") == str(claims.get("box") or "")
                    and (x.get("kind") == "event" or x["path"].startswith(API))]  # fmt: skip
        # черновик показан, а ответа нет дольше 15 минут — событие NO_RESPONSE (проверка при чтении журнала)
        rows = mine_of()
        done = {(x.get("documentId"), x.get("event")) for x in rows if x.get("kind") == "event"}
        now = clock.now()
        for x in rows:
            if x.get("kind") != "event" or x.get("event") != "CONFIRMATION_REQUESTED" or x.get("documentId") is None:
                continue
            did = x["documentId"]
            if any((did, e) in done for e in ("CONFIRMED", "DECLINED", "SIGNED", "NO_RESPONSE")):
                continue
            try:
                age = (now - datetime.fromisoformat(x["at"])).total_seconds()
            except ValueError:
                continue
            if age > NO_RESPONSE_AFTER:
                note_event(claims, "NO_RESPONSE", "system", "", did)
                done.add((did, "NO_RESPONSE"))
        return JSONResponse(list(reversed(mine_of()))[:200])

    @app.post(INTERNAL + "/audit")
    async def audit(request: Request) -> Response:
        """Событие аудита от помощника или приложения: показан черновик на подтверждение, человек отказался."""
        claims = who(request, "read")
        body = await body_of(request)
        event = str(body.get("event") or "")
        if event not in ("CONFIRMATION_REQUESTED", "DECLINED", "CONFIRMED"):
            raise ApiError(400, "Поле event: CONFIRMATION_REQUESTED, CONFIRMED или DECLINED")
        raw_id = body.get("documentId")
        did = int(raw_id) if isinstance(raw_id, (int, str)) and str(raw_id).isdigit() else None
        amount = str(body["amount"])[:32] if body.get("amount") is not None else None
        payee = str(body["payee"])[:200] if body.get("payee") else None
        # решение человека («да», «нет», кнопка) помощник передаёт от его имени; показ черновика — действие помощника
        said = body.get("actor")
        header_actor = "assistant" if request.headers.get("x-channel") else "client"
        actor = said if said in ("client", "assistant") else header_actor
        rid = request.headers.get("x-request-id", "")
        if event == "CONFIRMATION_REQUESTED" and did is not None and any(
            x.get("kind") == "event" and x.get("event") == event and x.get("documentId") == did
            and x.get("clientId") == str(claims["sub"]) for x in bank.requests
        ):
            return JSONResponse({"duplicate": True})  # черновик правили — подтверждение по нему уже запрошено
        return JSONResponse(note_event(claims, event, actor, rid, did, amount, payee))

    @app.get(INTERNAL + "/phone/messages")
    async def phone(request: Request) -> Response:
        claims = who(request, "phone")
        return JSONResponse(bank_of(claims).phone.get(int(claims["sub"]), []))

    # --- служебное: только по ключу; ключа нет — точек нет ------------------------------------------------------------
    def service(request: Request) -> None:
        given = request.headers.get(HEADER_SERVICE_KEY, "")
        if not service_key or not secrets.compare_digest(given.encode(), service_key.encode()):
            raise ApiError(404, "Нет такого маршрута")

    @app.post("/_service/reset")
    async def reset(request: Request) -> Response:
        service(request)
        # набор данных: «own» — свой (data-v2), «original» — файлы организаторов; не назван — тот, что при запуске
        try:
            wanted = json.loads(await request.body() or b"{}").get("set")
        except (ValueError, AttributeError):
            wanted = None
        sets = {"own": ROOT / TZ_DATA_OWN, "original": ROOT / TZ_DATA_ORIGINAL}
        if wanted is not None and (wanted not in sets or not (sets[wanted] / "clients.json").is_file()):
            raise ApiError(400, "Нет такого набора данных")
        boxes.clear()
        last_seen.clear()
        bank.load(sets.get(wanted, start_dir))
        if seed is not None:
            seed.load(bank.data_dir)
        return JSONResponse({"reset": True, "clients": len(bank.clients), "strictIban": bank.strict_iban})

    @app.get("/_service/faults")
    async def faults(request: Request) -> Response:
        service(request)
        return JSONResponse({"endpoints": list(ENDPOINTS), "modes": list(FAULT_MODES), "faults": bank.faults})

    @app.put("/_service/faults/{endpoint}")
    async def set_fault(endpoint: str, request: Request) -> Response:
        service(request)
        body = await body_of(request)
        count = body.get("count")
        bank.set_fault(endpoint, body.get("mode"), count=count if isinstance(count, int) and count > 0 else None,
                       seconds=float(body.get("seconds") or 8.0))  # fmt: skip
        return JSONResponse({"faults": bank.faults})

    @app.get("/_service/signatures")
    async def signature_counts(request: Request) -> Response:
        """Только документы, созданные на этом стенде: исходный набор предшествует журналу подписей."""
        from apps.mockbank_tz.store import ACCEPTED, EXECUTED

        service(request)
        executed = unsigned = 0
        for copy in (bank, *boxes.values()):
            signed = {did for did, _ in copy.signed.values()}
            for (cid, _), (_, did) in copy.created.items():
                doc = copy.own(cid, did)
                if doc["status"]["id"] in (ACCEPTED, EXECUTED):
                    executed += 1
                    unsigned += did not in signed
        return JSONResponse({"executed": executed, "unsigned_out": unsigned})

    @app.get("/_service/requests")
    async def requests(request: Request) -> Response:
        service(request)
        return JSONResponse(list(bank.requests))

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app

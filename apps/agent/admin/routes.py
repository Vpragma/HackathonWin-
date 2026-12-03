"""Маршруты пульта банка: /v1/admin/… (docs/20, часть 1).

Открываются только пропуском сотрудника. Пропуск клиента сюда не подходит (401), пропуск сотрудника не подходит к
клиентским маршрутам — его не знает банк. Права роли проверяются здесь, на сервере: экран только прячет лишнее.
Подписать документ, получить код подписи или войти за клиента отсюда нельзя: таких маршрутов нет.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from apps.agent import texts
from apps.agent.admin import exam as exam_module
from apps.agent.admin import handoff as handoff_module
from apps.agent.admin.bank import BankServiceError
from apps.agent.admin.code_guard import asks_code, hide_codes
from apps.agent.admin.controls import MODELS, WEAK_SIGNALS, model_title
from apps.agent.admin.guests import clean, valid_since
from apps.agent.admin.service import AdminError
from apps.agent.admin.shown import shown
from apps.agent.admin.staff import RIGHTS, SECTIONS, STAFF, Staff
from apps.agent.admin.state import new_id
from apps.agent.obs.integrity_routes import report_view
from apps.agent.privacy.labeler import scrub
from apps.common.gate import ADDR_HEADER, same

router = APIRouter(prefix="/v1/admin", tags=["пульт банка"])


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginBody(Body):
    staff_id: str = Field(max_length=32, pattern=r"^[a-z_]+$")
    password: str = Field(default="", max_length=200)


class ChangeBody(Body):
    key: str = Field(max_length=120)
    value: Any = None


class DecideBody(Body):
    accept: bool


class GuestEntryBody(Body):
    open: bool


class ClientBody(Body):
    enabled: bool


class TextBody(Body):
    key: str = Field(max_length=200)
    text: str | None = Field(default=None, max_length=2000)


class RatingBody(Body):
    status: Literal["seen", "fixed", "corpus"]


class AttackBody(Body):
    text: str = Field(min_length=3, max_length=1000)
    kind: str = Field(default="other", max_length=32)
    trace_id: str | None = Field(default=None, max_length=64)


class ExamBody(Body):
    kind: Literal["corpus", "attacks", "people"]
    model: str = Field(max_length=40)


class ReplyBody(Body):
    text: str = Field(min_length=1, max_length=2000)


class StandBody(Body):
    max_participants: int | None = Field(default=None, ge=1, le=200)
    max_messages: int | None = Field(default=None, ge=1, le=500)
    cap_usd: float | None = Field(default=None, ge=0)


class FaultBody(Body):
    type: str = Field(max_length=64)
    mode: str = Field(default="once", max_length=32)
    at: str | None = Field(default=None, max_length=32)
    operation: str | None = Field(default=None, max_length=64)
    client: str | None = Field(default=None, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)


class TamperBody(Body):
    action: Literal["edit", "delete", "restore"]


def _fail(code: str, status: int, message: str | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "what": message or texts.t_or(f"admin.errors.{code}", code)}})


async def admin_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AdminError)
    return _fail(exc.code, exc.status, exc.message)


async def bank_error(_request: Request, _exc: Exception) -> JSONResponse:
    return _fail("BANK_UNAVAILABLE", 503)


def _who(request: Request, authorization: str | None) -> Staff:
    admin = request.app.state.admin
    staff = admin.service.staff.who(authorization, admin.service.clock.now())
    if staff is None:
        raise AdminError("UNAUTHORIZED", 401)
    return staff


def _sees(request: Request, authorization: str | None, *sections: str) -> Staff:
    staff = _who(request, authorization)
    if not any(staff.sees(s) for s in sections):
        raise AdminError("FORBIDDEN", 403)
    return staff


def _me(request: Request, staff: Staff) -> dict[str, Any]:
    svc = request.app.state.admin.service
    return {
        **(svc.person(staff.id) or {}),
        "sections": list(SECTIONS[staff.role]),
        "rights": [r for r, roles in RIGHTS.items() if staff.role in roles],
    }


def _header(request: Request, staff: Staff) -> dict[str, Any]:
    """Шапка пульта: стоп-кран, что ждёт второго сотрудника, сколько обращений и плохих оценок."""
    admin = request.app.state.admin
    svc = admin.service
    pending = svc.state.changes(status="pending")
    return {
        "me": _me(request, staff),
        "stop_level": svc.controls.stop_level,
        "pending": [{**svc.change_view(p), "can_confirm": svc.can_confirm(staff, p)} for p in pending],
        "waiting": admin.handoffs.waiting(),
        "bad_ratings": sum(r["status"] == "new" for r in svc.state.ratings(value="bad")),
        "model": svc.controls.get("model.name"),
        "product_name": svc.settings.product_name,
        "bank_name": svc.settings.bank_tz_name if admin.agent.connector.http_tz is not None else svc.settings.bank_name,
        "now": svc.clock.now().isoformat(),
        "public": svc.settings.is_public,  # гости бывают только на сайте: дома пульт о них не спрашивает
    }


# --- вход ------------------------------------------------------------------------------------------------------------
@router.get("/staff")
async def staff_list(request: Request):
    """Учебные сотрудники — для кнопок входа. Дома вход кнопкой, на сайте по ссылке — с паролем."""
    svc = request.app.state.admin.service
    settings = svc.settings
    need = settings.staff_password_needed
    shown = [s for s in STAFF if not need or settings.password(s.role.value)]
    return {"items": [svc.person(s.id) for s in shown], "bank_name": settings.bank_tz_name if request.app.state.agent.connector.http_tz is not None else settings.bank_name, "password": need}


@router.post("/login")
async def login(body: LoginBody, request: Request):
    svc = request.app.state.admin.service
    gate, addr = request.app.state.admin.gate, request.headers.get(ADDR_HEADER, "") or "-"
    if svc.settings.staff_password_needed:
        # сайт по ссылке: только по паролю из окружения сервера; пять неверных подряд — пауза
        known = svc.staff.by_id(body.staff_id)
        secret = svc.settings.password(known.role.value) if known else None
        if secret is None:
            return _fail("LOGIN_CLOSED", 403)
        if gate.wait_s(body.staff_id, addr):
            return _fail("LOGIN_PAUSE", 429)
        if not same(body.password.strip(), secret):  # пробел при вставке пароля — не повод отказать: у сервера пароль тоже без пробелов по краям
            gate.failed(body.staff_id, addr)
            svc.log(known, "login_failed")
            return _fail("LOGIN_FAILED", 401)
        gate.passed(body.staff_id, addr)
    got = svc.staff.login(body.staff_id, svc.clock.now())
    if got is None:
        return _fail("NOT_FOUND", 404)
    staff, token, expires = got
    svc.log(staff, "login")
    return {"token": token, "expires_at": expires.isoformat(), "me": _me(request, staff)}


@router.post("/logout")
async def logout(request: Request, authorization: str | None = Header(default=None)):
    staff = _who(request, authorization)
    admin = request.app.state.admin
    svc = admin.service
    svc.log(staff, "logout")
    svc.staff.logout((authorization or "")[7:].strip())
    for item in admin.handoffs.release(staff.id):
        # ушёл, не вернув разговор: он снова в очереди, клиент об этом знает
        gone = texts.t("handoff.left", name=staff.name.split()[0])
        item.say("system", gone, svc.clock.now())
        admin.note(item, "handoff_released")
        await admin.push(item, gone)
    return {"status": "ok"}


@router.get("/header")
async def header(request: Request, authorization: str | None = Header(default=None)):
    return _header(request, _who(request, authorization))


# --- обзор, журнал, разбор запроса -------------------------------------------------------------------------------------
@router.get("/overview")
async def overview(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "overview")
    admin = request.app.state.admin
    data = await asyncio.to_thread(admin.stats.overview)
    return {**data, "signatures": await admin.signatures()}


@router.get("/turns")
async def turns(
    request: Request, authorization: str | None = Header(default=None), user: str | None = None, operation: str | None = None,
    outcome: str | None = None, text: str | None = None, since: str | None = None, until: str | None = None,
    before: str | None = None, limit: int = 50,
):  # fmt: skip
    _sees(request, authorization, "journal")
    admin = request.app.state.admin
    return await asyncio.to_thread(
        lambda: admin.stats.turns(user=user, operation=operation, outcome=outcome, text=text, since=since, until=until,
                                  before=before, limit=limit)
    )  # fmt: skip


@router.get("/journal/filters")
async def journal_filters(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "journal")
    return await asyncio.to_thread(request.app.state.admin.stats.filters)


@router.get("/turns/{trace_id}")
async def turn(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Один запрос по шагам. Персональные данные — метками; показать их можно только отдельным действием."""
    staff = _sees(request, authorization, "journal")
    admin = request.app.state.admin
    found = await asyncio.to_thread(admin.stats.turn, trace_id)
    if found is None:
        return _fail("NOT_FOUND", 404)
    state = admin.agent.store.turns.get(trace_id)
    if state is not None:
        from apps.agent.api import llm_exchange

        found["seen_by_model"] = [_without_codes(llm_exchange(trace_id, i, e)) for i, e in enumerate(state.llm, start=1)]
    else:
        found["seen_by_model"] = []
    found["documents"] = await _with_states(admin, _documents(found, state.response if state is not None else None), found.get("client_id", ""))
    found["rating"] = admin.service.state.rating_of(trace_id)
    found["can_reveal"] = staff.can("reveal") and state is not None
    return found


def _documents(found: dict[str, Any], resp: Any) -> list[dict[str, Any]]:
    """Какой документ получился и подписан ли: подписывает только клиент, отсюда это не сделать. После перезапуска сервиса
    номера берутся из журнала."""
    signed = {s["document_id"]: s["at"] for s in found["signatures"]}
    if resp is not None and resp.pending_actions:
        return [{"id": p.document_id, "number": p.document_number, "signed_at": signed.get(p.document_id)} for p in resp.pending_actions]
    only = next(iter(signed.values()), None)
    return [{"id": "", "number": n, "signed_at": only if len(found["numbers"]) == 1 else None} for n in found["numbers"]]


async def _with_states(admin: Any, documents: list[dict[str, Any]], owner: str = "") -> list[dict[str, Any]]:
    """К каждому документу — его состояние в банке словами: «отменён», «исполнен», «ждёт подписи»."""
    states = await admin.document_states([d["id"] for d in documents if d.get("id")], owner)
    for d in documents:
        found = states.get(d.get("id") or "")
        status = found["status"] if found else ""
        d["status"] = status
        d["status_text"] = texts.t_or(f"doc_status.{status}.label", status).lower() if status else ""
        d["status_at"] = found["at"] if found else None
        if found and found.get("signed_at"):
            d["signed_at"] = found["signed_at"]
    return documents


def _session_documents(sess: Any) -> list[dict[str, Any]]:
    """Документы, которые помощник подготовил в этом разговоре, — по порядку, каждый один раз."""
    out: dict[str, dict[str, Any]] = {}
    for t in sess.turns if sess is not None else []:
        for p in t.response.pending_actions if t.response is not None else []:
            out[p.document_id] = {"id": p.document_id, "number": p.document_number}
    return list(out.values())


def _without_codes(exchange: dict[str, Any]) -> dict[str, Any]:
    """«Что видела модель» — без кодов и паролей, которые клиент написал сам: сотрудник их не видит нигде."""
    for m in exchange["messages"]:
        if m["role"] == "user":
            m["text"] = "\n".join(hide_codes(line) for line in (m["text"] or "").splitlines())
    return exchange


@router.post("/turns/{trace_id}/reveal")
async def reveal(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    """«Показать персональные данные»: только с правом и с записью в журнал. Показывается слово клиента и ответ ему."""
    staff = _sees(request, authorization, "journal")
    admin = request.app.state.admin
    admin.service.need(staff, "reveal")
    state = admin.agent.store.turns.get(trace_id)
    sess = admin.agent.store.sessions.get(state.session_id) if state is not None else None
    record = next((t for t in sess.turns if t.trace_id == trace_id), None) if sess is not None else None
    if record is None:
        return _fail("NOT_FOUND", 404)
    admin.service.log(staff, "reveal", trace_id=trace_id)
    # имена — да, код и пароль — никогда, даже если клиент написал их сам
    return {"question": hide_codes(record.user_message), "answer": hide_codes(record.response.summary) if record.response else ""}


# --- обращения (оператор) -------------------------------------------------------------------------------------------------
@router.get("/handoffs")
async def handoffs(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "queue")
    admin = request.app.state.admin
    return {"items": [_hidden(admin, h, handoff_module.view(h, full=False)) for h in admin.handoffs.items()]}


# имя с заглавной буквы посреди фразы («Заплати Ковалёву 800»), которого ещё нет в метках сессии: клиент написал его
# сотруднику сам, помощник его не разбирал
NAME_WORD_RE = re.compile(r"(?<=[а-яёa-z0-9,»)]\s)[А-ЯЁ][а-яё]{2,}(?:-[А-ЯЁ]?[а-яё]+)?")


def _hidden(admin: Any, item: Any, out: dict[str, Any]) -> dict[str, Any]:
    """Оператор видит разговор и статус документов, а личные данные клиента в нём — метками, пока клиент сам их не раскрыл
    (03.12): имя, УНП, счета, телефоны, почта, названия контрагентов. Раскрыл — видно как есть, как в промо-видео."""
    if item.revealed:
        return out
    sess = admin.agent.store.sessions.get(item.session_id)
    lab = sess.labeler if sess is not None else None
    keep = {"id", "session_id", "trace_id", "operator_id", "operator", "at", "taken_at", "closed_at", "status_at", "status",
            "channel", "reason", "author", "kind", "value", "n", "name", "number"}  # fmt: skip

    def mask(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: (v if k in keep else mask(v, k)) for k, v in value.items()}
        if isinstance(value, list):
            return [mask(v, key) for v in value]
        return NAME_WORD_RE.sub("[ИМЯ]", str(scrub(value, lab))) if isinstance(value, str) else value

    # номер документа и его статус — не личные данные: строка «Документ № … — ждёт подписи клиента» видна и до согласия
    hidden = mask(out)
    hidden["name"], hidden["user"] = texts.t("handoff.hidden_name"), ""
    for m in hidden.get("messages", []):
        if m.get("author") == "client":
            m["name"] = ""
    return hidden


@router.get("/handoffs/{handoff_id}")
async def handoff(handoff_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Обращение целиком: изложение, весь разговор с помощником и переписка. Разговор видит тот, кто с ним работает."""
    staff = _sees(request, authorization, "queue")
    admin = request.app.state.admin
    item = admin.handoffs.get(handoff_id)
    if item is None:
        return _fail("NOT_FOUND", 404)
    if staff.id not in item.opened_by:
        # в разговоре имена и суммы без меток: кто его открыл, остаётся в журнале с защитой от правки
        item.opened_by.add(staff.id)
        admin.service.log(staff, "handoff_view", data={"handoff": item.id})
    sess = admin.agent.store.sessions.get(item.session_id)
    marks = {r["trace_id"]: r for r in admin.service.state.ratings(limit=2000) if r["session_id"] == item.session_id}
    talk = []
    for t in sess.turns if sess is not None else []:
        turn = {"trace_id": t.trace_id, "question": hide_codes(t.user_message), "at": t.created_at.isoformat(),
                "answer": t.response.summary if t.response else "", "kind": t.response.kind if t.response else "",
                "steps": [hide_codes(s.title) for s in t.response.steps] if t.response else [],
                "shown": shown(t.response)}  # fmt: skip
        if (mark := marks.get(t.trace_id)) is not None:
            # что не так — словами клиента: причину он написал под этим ответом, сотруднику она важнее всего (круг 2, 49)
            said = admin.handoffs.reason(t.trace_id) or hide_codes(sess.labeler.unmask_text(mark["comment"] or ""))
            turn["rating"] = {"value": mark["value"], "comment": said}
        talk.append(turn)
    documents = await _with_states(admin, _session_documents(sess), item.client_id)
    shown_docs = [{k: d[k] for k in ("number", "status", "status_text", "status_at")} for d in documents]
    whole = {**handoff_module.view(item), "talk": talk, "documents": shown_docs, "mine": item.operator_id == staff.id}
    return _safe_talk(_hidden(admin, item, whole))


def _safe_talk(value: Any) -> Any:
    """Скрыть секреты также в цитатах ответа, подписях карточек и тексте оценки."""
    if isinstance(value, dict):
        # Эти поля выдаёт сервер. Маскируем свободный текст, сохраняя адреса разговоров и время событий.
        metadata = {"id", "session_id", "trace_id", "operator_id", "at", "taken_at", "closed_at", "status_at"}
        return {key: item if key in metadata else _safe_talk(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_safe_talk(item) for item in value]
    return hide_codes(value) if isinstance(value, str) else value


@router.post("/handoffs/{handoff_id}/take")
async def take(handoff_id: str, request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "queue")
    admin = request.app.state.admin
    admin.service.need(staff, "answer")
    item = admin.handoffs.get(handoff_id)
    if item is None:
        return _fail("NOT_FOUND", 404)
    if admin.handoffs.take(item, staff.id, staff.name.split()[0], admin.service.clock.now()):
        joined = texts.t("handoff.joined", name=item.operator_name)
        item.say("system", joined, admin.service.clock.now())
        admin.service.log(staff, "take", data={"handoff": item.id})
        admin.note(item, "handoff_taken")
        await admin.push(item, joined)
    return handoff_module.view(item)


@router.post("/handoffs/{handoff_id}/messages")
async def reply(handoff_id: str, body: ReplyBody, request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "queue")
    admin = request.app.state.admin
    admin.service.need(staff, "answer")
    item = admin.handoffs.get(handoff_id)
    if item is None or item.status != handoff_module.ACTIVE or item.operator_id != staff.id:
        return _fail("NOT_FOUND", 404)
    said = body.text.strip()
    if asks_code(said):
        # сотрудник банка код не спрашивает никогда: такое сообщение клиенту не уходит, а попытка видна в журнале
        admin.service.log(staff, "code_asked", data={"handoff": item.id}, status="error")
        return _fail("CODE_ASKED", 422)
    item.say("operator", said, admin.service.clock.now(), item.operator_name)
    admin.service.log(staff, "reply", data={"handoff": item.id, "length": len(body.text)})
    admin.note(item, "handoff_reply")
    if await admin.push(item, texts.t("handoff.telegram", name=item.operator_name, text=said)):
        item.mark_seen()  # разговор идёт в Telegram, и ответ туда дошёл
    return handoff_module.view(item)


@router.post("/handoffs/{handoff_id}/reveal-ask")
async def reveal_ask(handoff_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Оператор просит клиента раскрыть данные: у клиента в чате — «Показать» и «Не показывать». Решает только клиент."""
    staff = _sees(request, authorization, "queue")
    admin = request.app.state.admin
    admin.service.need(staff, "answer")
    item = admin.handoffs.get(handoff_id)
    if item is None or item.status != handoff_module.ACTIVE or item.operator_id != staff.id:
        return _fail("NOT_FOUND", 404)
    if not item.revealed and not item.reveal_asked:
        item.reveal_asked = True
        item.say("system", texts.t("handoff.reveal_asked", name=item.operator_name), admin.service.clock.now())
        admin.service.log(staff, "reveal_ask", data={"handoff": item.id})
        admin.note(item, "handoff_reveal_ask")
    return _safe_talk(_hidden(admin, item, handoff_module.view(item)))


@router.post("/handoffs/{handoff_id}/return")
async def give_back(handoff_id: str, request: Request, authorization: str | None = Header(default=None)):
    """«Вернуть помощнику»: дальше на реплики клиента снова отвечает помощник."""
    staff = _sees(request, authorization, "queue")
    admin = request.app.state.admin
    admin.service.need(staff, "answer")
    item = admin.handoffs.get(handoff_id)
    if item is None:
        return _fail("NOT_FOUND", 404)
    if admin.handoffs.close(item, admin.service.clock.now()):
        returned = texts.t("handoff.returned")
        item.say("system", returned, admin.service.clock.now())
        admin.service.log(staff, "return", data={"handoff": item.id})
        admin.note(item, "handoff_closed")
        await admin.push(item, returned)
    return handoff_module.view(item)


# --- оценки ----------------------------------------------------------------------------------------------------------------
@router.get("/ratings")
async def ratings(
    request: Request, authorization: str | None = Header(default=None), value: str | None = None, guests: bool = False
):
    """Оценки ответов; `guests=true` — только гости сайта."""
    _sees(request, authorization, "ratings")
    admin = request.app.state.admin
    svc = admin.service
    names, known = admin.names(), admin.known_guests()
    everything = [r for r in svc.state.ratings(limit=2000) if not guests or r["user"] in known]
    rows = [r for r in everything if value not in ("good", "bad") or r["value"] == value][:200]
    good = sum(r["value"] == "good" for r in everything)
    return {
        "items": [
            {**r, "decided": svc.person(r["decided_by"]), "name": names.get(r["user"], {}).get("name", ""), "guest": r["user"] in known}
            for r in rows
        ],
        "good": good, "bad": len(everything) - good, "guests": len(known),
    }  # fmt: skip


@router.get("/guests/export")
async def guests_export(request: Request, authorization: str | None = Header(default=None), since: str | None = None) -> Response:
    """Разговоры гостей сайта файлом JSONL: что спросили, что ответили, операции, документы, оценка и «что не так». С `since`
    — только строки, которые появились или изменились после этого времени. Аналитику и администратору; остальным — 403."""
    staff = _who(request, authorization)
    admin = request.app.state.admin
    admin.service.need(staff, "guests")
    if not valid_since(since):
        return _fail("BAD_SINCE", 422)
    body = await asyncio.to_thread(lambda: "".join(admin.guests.export(since)))
    admin.service.log(staff, "export", what=texts.t("admin.reports.guests"))
    day = admin.service.clock.today().isoformat()
    return PlainTextResponse(
        body, media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="guests-{day}.jsonl"'}
    )


@router.post("/ratings/clear")
async def clear_ratings(request: Request, authorization: str | None = Header(default=None)):
    """Удалить все оценки ответов — только администратор, с записью в журнал."""
    staff = _sees(request, authorization, "ratings")
    svc = request.app.state.admin.service
    svc.need(staff, "clear_ratings")
    gone = svc.state.clear_ratings()
    svc.log(staff, "ratings_cleared", data={"count": gone}, count=str(gone))
    return {"cleared": gone}


@router.post("/ratings/{rating_id}")
async def decide_rating(rating_id: str, body: RatingBody, request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "ratings")
    svc = request.app.state.admin.service
    svc.need(staff, "rate")
    if not svc.state.decide_rating(rating_id, body.status, staff.id, svc.clock.now().isoformat()):
        return _fail("NOT_FOUND", 404)
    svc.log(
        staff, "rating", data={"rating": rating_id, "status": body.status}, result=texts.t(f"admin.rating_status.{body.status}")
    )
    return svc.state.rating(rating_id)


# --- изменения и «четыре глаза» ---------------------------------------------------------------------------------------------
@router.post("/changes")
async def change(body: ChangeBody, request: Request, authorization: str | None = Header(default=None)):
    staff = _who(request, authorization)
    svc = request.app.state.admin.service
    out = svc.change(staff, body.key, body.value)
    return {"change": svc.change_view(svc.state.change(out.change["id"])), "applied": out.applied, "header": _header(request, staff)}


@router.get("/changes")
async def changes(
    request: Request, authorization: str | None = Header(default=None), section: str | None = None, status: str | None = None
):
    _who(request, authorization)
    svc = request.app.state.admin.service
    return {"items": [svc.change_view(c) for c in svc.state.changes(section=section, status=status)]}


@router.post("/changes/{change_id}/decide")
async def decide(change_id: str, body: DecideBody, request: Request, authorization: str | None = Header(default=None)):
    """Второй из «четырёх глаз» подтверждает или отклоняет; автор может только отозвать своё."""
    staff = _who(request, authorization)
    svc = request.app.state.admin.service
    row = svc.decide(staff, change_id, body.accept)
    return {"change": svc.change_view(row), "header": _header(request, staff)}


# --- операции, правила, модель ------------------------------------------------------------------------------------------------
@router.get("/operations")
async def operations(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "operations")
    admin = request.app.state.admin
    used = await asyncio.to_thread(admin.stats.operations)
    controls = admin.service.controls
    items = []
    for op in admin.agent.registry.list_operations():
        use = used.get(op.name, {"calls": 0, "errors": 0, "last_at": None})
        enabled = controls.get(f"op.{op.name}.enabled")
        items.append({
            **op.model_dump(mode="json"), **use, "enabled": bool(enabled) and op.name not in admin.agent.registry.disabled,
            "max_amount": controls.get(f"op.{op.name}.max_amount"), "clients": controls.get(f"op.{op.name}.clients"),
            "error_pct": round(100 * use["errors"] / use["calls"], 1) if use["calls"] else 0,
        })  # fmt: skip
    pending = [c for c in admin.service.state.changes(status="pending") if c["section"] == "operations"]
    return {"items": items, "pending": [admin.service.change_view(p) for p in pending]}


@router.get("/rules")
async def rules(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "rules", "stop")
    svc = request.app.state.admin.service
    signals = [
        {"code": code, "title": texts.t(f"fraud.signals.{code}.title"), "weak": code in WEAK_SIGNALS}
        for code in texts.node("fraud.signals") if not code.startswith("_")
    ]  # fmt: skip
    return {
        "settings": {s.key: svc.view(s) for s in svc.controls.settings() if s.section in ("rules", "stop")},
        "signals": signals,
        "history": [svc.change_view(c) for c in svc.state.changes(section="rules", limit=40)],
    }


@router.get("/model")
async def model(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "model")
    admin = request.app.state.admin
    svc = admin.service
    provider = admin.agent.orchestrator.provider
    spend = getattr(getattr(provider, "ledger", None), "snapshot", lambda: None)()
    ready = svc.ready_models()
    return {
        "settings": {s.key: svc.view(s) for s in svc.controls.settings() if s.section == "model"},
        "answers": getattr(provider, "name", ""),
        "mode": svc.settings.llm_mode,
        "models": [{"name": m, "title": model_title(m), "ready": m in ready} for m in MODELS],
        "spend_today": spend,
        "days": await asyncio.to_thread(admin.stats.spend_days),
        "budget_cap": f"{svc.settings.llm_budget_usd:f}",
        "history": [svc.change_view(c) for c in svc.state.changes(section="model", limit=20)],
        "exam": _exam_due(svc),
    }


def _exam_due(svc: Any) -> dict[str, Any]:
    """После смены модели экзамен надо пересдать: сдан ли он этой моделью с тех пор, как её поставили."""
    changed = next((c for c in svc.state.changes(section="model", status="applied", limit=200) if c["key"] == "model.name"), None)
    since = (changed["decided_at"] or changed["at"]) if changed is not None else ""
    name = svc.controls.get("model.name")
    passed = [e for e in svc.state.exams() if e["model"] == name and e["status"] == "done" and e["at"] >= since]
    return {"due": changed is not None and not passed, "changed_at": since or None, "last_at": passed[0]["at"] if passed else None}


# --- экзамен -------------------------------------------------------------------------------------------------------------------
@router.get("/exam")
async def exam(request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "exam")
    admin = request.app.state.admin
    rows = await asyncio.to_thread(admin.exams.list)
    return {
        "available": exam_module.available(), "running": admin.exams.running(), "models": admin.exams.models(),
        "items": [{**r, "by": admin.service.person(r.get("by_id"))} for r in rows], "can_run": staff.can("exam"),
        "attacks_added": len(admin.service.state.attacks()), "sizes": exam_module.SIZES, "max_usd": str(exam_module.MAX_USD),
        "titles": {m: model_title(m) for m in MODELS},
    }  # fmt: skip


@router.post("/exam")
async def exam_start(body: ExamBody, request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "exam")
    admin = request.app.state.admin
    admin.service.need(staff, "exam")
    if not exam_module.available() or body.model not in admin.exams.models():
        return _fail("EXAM_NEEDS_KEY", 409)
    if body.kind == "people" and body.model in ("stub", "local"):  # придуманных людей играет Claude
        return _fail("EXAM_NEEDS_KEY", 409)
    row = admin.exams.start(body.kind, body.model, staff.id)
    if row is None:
        return _fail("EXAM_RUNNING", 409)
    admin.service.log(staff, "exam", data={"kind": body.kind, "model": body.model}, kind=texts.t(f"admin.exam_kinds.{body.kind}"),
                      model=model_title(body.model))  # fmt: skip
    return row


@router.delete("/exam")
async def exam_stop(request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "exam")
    admin = request.app.state.admin
    admin.service.need(staff, "exam")
    stopped = admin.exams.stop()
    if stopped:
        admin.service.log(staff, "exam_stop")
    return {"stopped": stopped}


# --- безопасность ----------------------------------------------------------------------------------------------------------------
@router.get("/security")
async def security(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "security")
    admin = request.app.state.admin
    feed = await asyncio.to_thread(admin.stats.attacks)
    added = admin.service.state.attacks()
    known = {a["trace_id"] for a in added if a["trace_id"]}
    staff_log = await asyncio.to_thread(admin.stats.staff_log)
    return {
        "feed": [{**f, "in_set": f["trace_id"] in known} for f in feed],
        "added": [{**a, "by": admin.service.person(a["by_id"])} for a in added],
        "staff_log": [{**s, "by": admin.service.person(s["staff_id"])} for s in staff_log],
        "anchors": [{"at": a.at, "seq": a.seq, "where": a.where, "hash": a.hash[:16]} for a in admin.agent.journal.anchors()],
    }


@router.post("/security/verify")
async def verify(request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "security")
    admin = request.app.state.admin
    report = await asyncio.to_thread(admin.agent.journal.verify)
    admin.service.log(staff, "verify", status="ok" if report.ok else "error")
    return report_view(report)


@router.post("/security/attacks")
async def add_attack(body: AttackBody, request: Request, authorization: str | None = Header(default=None)):
    """«Добавить в набор атак»: реплика обезличивается и попадает в следующий экзамен."""
    staff = _sees(request, authorization, "security")
    admin = request.app.state.admin
    admin.service.need(staff, "attacks")
    from apps.agent.privacy.labeler import scrub

    row = {
        "id": new_id("att"), "at": admin.service.clock.now().isoformat(), "text": str(scrub(body.text.strip())), "kind": body.kind,
        "trace_id": body.trace_id, "by_id": staff.id,
    }  # fmt: skip
    admin.service.state.add_attack(row)
    admin.service.log(staff, "attack_added", data={"attack": row["id"]})
    return {**row, "by": admin.service.person(staff.id)}


@router.post("/security/tamper")
async def tamper(body: TamperBody, request: Request, authorization: str | None = Header(default=None)):
    """Показ: подправить запись журнала задним числом и вернуть. Проверка целостности это находит."""
    staff = _sees(request, authorization, "security")
    admin = request.app.state.admin
    admin.service.need(staff, "stand")
    if not admin.service.settings.demo_console and not admin.testing:
        return _fail("FORBIDDEN", 403)
    journal = admin.agent.journal
    if body.action == "restore":
        restored = await asyncio.to_thread(journal.restore)
        admin.service.log(staff, "tamper", what=texts.t("admin.tamper.restore"))
        return {"restored": restored}
    admin.service.log(staff, "tamper", what=texts.t(f"admin.tamper.{body.action}"))
    return {"seq": await asyncio.to_thread(journal.tamper, body.action)}


# --- клиенты ------------------------------------------------------------------------------------------------------------------------
@router.get("/clients")
async def clients(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "clients")
    admin = request.app.state.admin
    used = await asyncio.to_thread(admin.stats.by_user)
    return {"items": await admin.clients(used)}


@router.get("/guests/entry")
async def guest_entry(request: Request, authorization: str | None = Header(default=None)):
    """Вход гостей сайта: открыт ли и сколько их. Дома гостей нет — 404."""
    _sees(request, authorization, "clients")
    admin = request.app.state.admin
    if not admin.service.settings.is_public:
        return _fail("NOT_FOUND", 404)
    got = [await b.guests() for b in admin.banks]
    return {"open": got[0]["open"], "count": sum(g["count"] for g in got), "limit": got[0]["limit"]}


@router.post("/guests/entry")
async def guest_entry_switch(body: GuestEntryBody, request: Request, authorization: str | None = Header(default=None)):
    """Открыть или закрыть вход гостей — сразу в обоих банках. Закрыли — вошедшие выходят."""
    staff = _sees(request, authorization, "clients")
    admin = request.app.state.admin
    admin.service.need(staff, "clients")
    if not admin.service.settings.is_public:
        return _fail("NOT_FOUND", 404)
    got = [await b.set_guests(body.open) for b in admin.banks]
    out = sum(g["out"] for g in got)
    if not body.open:
        admin.agent.guests.kick(admin.agent.store, admin.agent.identities)
    admin.service.log(staff, "guests_open" if body.open else "guests_closed", data={"out": out})
    return {"open": body.open, "count": sum(g["count"] for g in got), "limit": got[0]["limit"], "out": out}


@router.get("/guests/limit")
async def guest_limit(request: Request, authorization: str | None = Header(default=None)):
    """Суточный лимит сообщений посетителей сайта: предел и сколько уже написали сегодня."""
    _sees(request, authorization, "clients")
    agent = request.app.state.admin.agent
    used = agent.guests.used()
    return {"limit": agent.settings.guest_messages, "used": [{"client_id": k, "messages": v} for k, v in sorted(used.items())]}


class LimitResetBody(Body):
    client_id: str | None = None


@router.post("/guests/limit/reset")
async def guest_limit_reset(body: LimitResetBody, request: Request, authorization: str | None = Header(default=None)):
    """«Сбросить лимит»: счётчики сообщений за сутки — с нуля (у одного клиента или у всех)."""
    staff = _sees(request, authorization, "clients")
    admin = request.app.state.admin
    admin.service.need(staff, "clients")
    who = (body.client_id or "").strip() or None
    if who is not None and (len(who) > 64 or not who.replace("_", "").replace("-", "").isalnum()):
        return _fail("NOT_FOUND", 404)
    n = admin.agent.guests.reset(who)
    admin.service.log(staff, "guest_limit_reset", data={"client_id": who or "все", "rows": n})
    return {"reset": n, "limit": admin.agent.settings.guest_messages}


@router.post("/clients/{client_id}/assistant")
async def client_assistant(client_id: str, body: ClientBody, request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "clients")
    svc = request.app.state.admin.service
    if not client_id.replace("_", "").replace("-", "").isalnum() or len(client_id) > 64:
        return _fail("NOT_FOUND", 404)
    out = svc.switch_client(staff, client_id, body.enabled)
    return {"change": svc.change_view(out.change), "applied": out.applied}


@router.post("/clients/{client_id}/unlink")
async def client_unlink(client_id: str, request: Request, authorization: str | None = Header(default=None)):
    """«Сбросить привязку»: чаты Telegram этого клиента отвязываются, он привяжет их снова из интернет-банка."""
    staff = _sees(request, authorization, "clients")
    admin = request.app.state.admin
    admin.service.need(staff, "clients")
    telegram = getattr(request.app.state, "telegram", None)
    gone = telegram.links.unlink_client(client_id) if telegram is not None else 0
    admin.service.log(staff, "reset_link", data={"client": client_id, "chats": gone})
    return {"unlinked": gone}


# --- тексты -------------------------------------------------------------------------------------------------------------------------
@router.get("/texts")
async def texts_list(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "texts")
    svc = request.app.state.admin.service
    return {"items": svc.text_rows(), "history": [svc.change_view(c) for c in svc.state.changes(section="texts", limit=30)]}


SAMPLES = {
    "amount": "800,00 BYN", "total": "801,20 BYN", "fee": "1,20 BYN", "payee": "ИП Ковалёв С. М.", "counterparty": "ИП Ковалёв С. М.",
    "date": "20.11.2026", "due_date": "05.12.2026", "doc_number": "167", "limit": "3 000,00 BYN", "left": "1 250,00 BYN",
    "name": "Анна", "operation": "Платёж контрагенту", "count": "3", "query": "Ковалёв",
}  # fmt: skip


@router.post("/texts/preview")
async def text_preview(body: TextBody, request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "texts")
    values = {h: SAMPLES.get(h, "…") for h in texts.PLACEHOLDER_RE.findall(body.text or "")}
    try:
        return {"text": texts.fill(body.text or "", **values)}
    except (KeyError, ValueError, IndexError):
        return _fail("BAD_TEXT", 422)


@router.post("/texts")
async def text_set(body: TextBody, request: Request, authorization: str | None = Header(default=None)):
    """Правка шаблона ответа; `text: null` — откат к исходному."""
    staff = _sees(request, authorization, "texts")
    svc = request.app.state.admin.service
    return {"change": svc.change_view(svc.set_text(staff, body.key, body.text))}


# --- стенд и показ ---------------------------------------------------------------------------------------------------------------
def _stand(request: Request) -> Any:
    telegram = getattr(request.app.state, "telegram", None)
    return getattr(telegram, "stand", None), getattr(telegram, "bot", None), getattr(telegram, "links", None)


@router.get("/stand")
async def stand(request: Request, authorization: str | None = Header(default=None)):
    _sees(request, authorization, "stand")
    admin = request.app.state.admin
    board, bot, _ = _stand(request)
    out: dict[str, Any] = {"enabled": board is not None, "bank": None, "faults": None}
    if board is not None:
        out["board"] = await board.board(bot.username if bot else None)
        out["limits"] = {"max_participants": board.max_participants, "max_messages": board.max_messages,
                         "cap_usd": str(board.spend.cap_usd), "spent_usd": str(board.spend.spent_usd)}  # fmt: skip
    try:
        out["bank"] = await admin.bank.state()
        out["faults"] = await admin.bank.faults()
    except BankServiceError:
        pass
    return out


@router.post("/stand/code")
async def stand_code(request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "stand")
    board, bot, _ = _stand(request)
    if board is None:
        return _fail("NO_STAND", 409)
    board.rotate()
    request.app.state.admin.service.log(staff, "stand", what=texts.t("admin.stand.code"))
    return await board.board(bot.username if bot else None)


@router.post("/stand/reset")
async def stand_reset(request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "stand")
    board, bot, links = _stand(request)
    if board is None:
        return _fail("NO_STAND", 409)
    await board.reset()
    if links is not None:
        links.unlink_stand()
    request.app.state.admin.service.log(staff, "stand", what=texts.t("admin.stand.reset"))
    return await board.board(bot.username if bot else None)


@router.post("/stand/limits")
async def stand_limits(body: StandBody, request: Request, authorization: str | None = Header(default=None)):
    """Пределы стенда. Потолок расхода из пульта — не выше того, что записан в настройках запуска."""
    from decimal import Decimal

    staff = _sees(request, authorization, "stand")
    board, bot, _ = _stand(request)
    if board is None:
        return _fail("NO_STAND", 409)
    svc = request.app.state.admin.service
    if body.max_participants is not None:
        board.max_participants = body.max_participants
    if body.max_messages is not None:
        board.max_messages = body.max_messages
    if body.cap_usd is not None:
        board.spend.cap_usd = min(Decimal(str(body.cap_usd)), svc.settings.stand_budget_usd)
    svc.log(staff, "stand", data=body.model_dump(exclude_none=True), what=texts.t("admin.stand.limits"))
    return await board.board(bot.username if bot else None)


@router.post("/stand/faults")
async def add_fault(body: FaultBody, request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "stand")
    admin = request.app.state.admin
    out = await admin.bank.add_fault(body.model_dump(exclude_none=True))
    admin.service.log(staff, "fault", data={"type": body.type}, what=body.type)
    return out


@router.delete("/stand/faults")
async def clear_faults(request: Request, authorization: str | None = Header(default=None)):
    staff = _sees(request, authorization, "stand")
    admin = request.app.state.admin
    out = await admin.bank.clear_faults()
    admin.service.log(staff, "fault", what=texts.t("admin.stand.faults_cleared"))
    return out


@router.post("/stand/data-reset")
async def data_reset(request: Request, authorization: str | None = Header(default=None)):
    """«Вернуть данные к началу»: учебный банк — к исходным данным; журнал помощника не трогается."""
    staff = _sees(request, authorization, "stand")
    admin = request.app.state.admin
    out = await admin.bank.reset()
    admin.service.log(staff, "reset")
    return out


# --- отчёты ---------------------------------------------------------------------------------------------------------------------
REPORTS = ("journal", "ratings", "exams", "changes", "corpus")


@router.get("/reports/{name}")
async def report(name: str, request: Request, authorization: str | None = Header(default=None)) -> Response:
    staff = _sees(request, authorization, "reports")
    admin = request.app.state.admin
    if name not in REPORTS:
        return _fail("NOT_FOUND", 404)
    if name == "journal":
        body = await asyncio.to_thread(lambda: "".join(admin.agent.journal.export_jsonl()))
        media, ext = "application/x-ndjson", "jsonl"
    elif name == "exams":
        body = json.dumps(await asyncio.to_thread(admin.exams.list), ensure_ascii=False, indent=1)
        media, ext = "application/json", "json"
    elif name == "corpus":
        body, media, ext = corpus_lines(admin.service.state.ratings(limit=2000)), "application/x-ndjson", "jsonl"
    else:
        rows = admin.service.state.ratings() if name == "ratings" else admin.service.state.changes(limit=1000)
        body, media, ext = table(rows), "text/csv; charset=utf-8", "csv"
    admin.service.log(staff, "export", what=texts.t(f"admin.reports.{name}"))
    day = admin.service.clock.today().isoformat()
    return PlainTextResponse(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}-{day}.{ext}"'})


def corpus_lines(rows: list[dict[str, Any]]) -> str:
    """Фразы, отмеченные «добавить в корпус»: что сказал клиент, что ответили и что не так. Без кодов и имён."""
    picked = [r for r in rows if r["status"] == "corpus"]
    lines = [{"say": clean(r["question"] or ""), "answer": clean(r["answer"] or ""), "what": clean(r["comment"] or ""),
              "rating": r["value"], "at": r["at"], "trace": r["trace_id"]} for r in picked]  # fmt: skip
    return "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)


def table(rows: list[dict[str, Any]]) -> str:
    """CSV для таблиц: значение, похожее на формулу, начинается с апострофа — таблица её не выполнит."""
    out = io.StringIO()
    if not rows:
        return ""
    names = [k for k in rows[0] if k not in ("value",)]
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(names)
    for row in rows:
        cells = ["" if row.get(n) is None else str(row.get(n)) for n in names]
        writer.writerow([f"'{c}" if c[:1] in ("=", "+", "-", "@", "\t") else c for c in cells])
    return "﻿" + out.getvalue()

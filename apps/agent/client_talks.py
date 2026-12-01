"""Разговоры клиента: недавние, новости от сотрудника банка и слова человека дословно (круг 2 проверяющих, находки 47 и 53).

    GET /v1/sessions                        — недавние разговоры этого клиента: название, время, говорит ли в нём сотрудник
    GET /v1/handoffs                        — где ответил сотрудник, а клиент ответа ещё не видел
    GET /v1/chat/turns/{trace_id}/words     — что человек написал, слово в слово: сама просьба и чем он её уточнил
    GET /v1/documents/{document_id}/iso     — значения реквизитов рядом с элементами ISO 20022

Ответ сотрудника клиент видит, где бы он ни был: нажал «Новый разговор», ушёл на «Операции», перезагрузил страницу. Увиденным
ответ считается, когда экран спросил сам разговор (`GET /v1/sessions/{id}/handoff`).

Слова дословно отдаются только тому, кто их написал: в журнале, в паспорте из маршрута и у модели вместо имён — метки. Коды и
пароли из слов вырезаны (`hide_codes`). Чужой разговор и чужой ход — 404.
"""

# ruff: noqa: E501  — длинные строки: тексты

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, Response

from apps.agent import texts
from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.handoff import CLOSED, Handoff
from apps.agent.api import _not_found, identify
from apps.agent.core.sessions import Session
from apps.common.bank import BankError
from apps.common.iso20022 import pain001

router = APIRouter(prefix="/v1", tags=["помощник"])

RECENT = 20  # столько разговоров показывает «Недавние»: список на один экран, а не архив
TITLE = 80


def _title(sess: Session) -> str:
    """Как разговор назван в списке: первые слова человека; начался с файла — так и сказано."""
    for turn in sess.turns:
        said = " ".join(hide_codes(turn.user_message or "").split())
        if said:
            return said if len(said) <= TITLE else said[: TITLE - 1].rstrip() + "…"
    return texts.t("recent.file")


def _news(item: Handoff) -> dict[str, Any]:
    last = next((m for m in reversed(item.messages) if m.author == "operator"), None)
    return {
        "session_id": item.session_id, "status": item.status, "unread": item.unread,
        "operator": (last.name if last is not None else "") or item.operator_name,
        "text": last.text if last is not None else "", "at": (last.at if last is not None else item.at).isoformat(),
    }  # fmt: skip


@router.get("/sessions")
async def recent(request: Request, authorization: str | None = Header(default=None)):
    """Недавние разговоры — сначала те, где говорили позже. Разговор без единой реплики в списке не нужен."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    store = request.app.state.agent.store
    admin = getattr(request.app.state, "admin", None)
    mine = [s for s in list(store.sessions.values()) if s.owner == ident.client_id and s.turns]
    order = sorted(enumerate(mine), key=lambda x: (x[1].turns[-1].created_at, x[0]), reverse=True)  # одно время — позже начатый первым
    rows = [s for _, s in order]
    talks = {h.session_id: h for h in admin.handoffs.of_client(ident.client_id)} if admin is not None else {}
    items = []
    for s in rows[:RECENT]:
        talk = talks.get(s.id)
        items.append({
            "session_id": s.id, "title": _title(s), "at": s.turns[-1].created_at.isoformat(),
            "human": talk.status if talk is not None else "none", "unread": talk.unread if talk is not None else 0,
        })  # fmt: skip
    return {"items": items}


@router.get("/handoffs")
async def news(request: Request, authorization: str | None = Header(default=None)):
    """Непрочитанные ответы сотрудника — с последнего. `open` — есть обращения, по которым ответ ещё может прийти."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    admin = getattr(request.app.state, "admin", None)
    mine = admin.handoffs.of_client(ident.client_id) if admin is not None else []
    fresh = sorted((_news(h) for h in mine if h.unread), key=lambda n: n["at"], reverse=True)
    return {"items": fresh, "unread": sum(n["unread"] for n in fresh), "open": any(h.status != CLOSED for h in mine)}


@router.get("/chat/turns/{trace_id}/words")
async def words(trace_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Слова человека дословно — для паспорта и журнала на его же экране. Ход забыт (перезапуск) — 404: останутся метки."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    store = request.app.state.agent.store
    state = store.owned_turn(trace_id, ident.client_id)
    sess = store.owned_session(state.session_id, ident.client_id) if state is not None else None
    said = _deed(store, sess, trace_id) if sess is not None else []
    if not said:
        return _not_found()
    # text — эта реплика; asked — с чего дело началось; answers — чем его уточнили (кнопки и слова по порядку)
    return {"text": said[-1], "asked": said[0], "answers": said[1:]}


def _deed(store: Any, sess: Session, trace_id: str) -> list[str]:
    """Реплики одного дела от первой до этой. «Услуги связи… — как в прошлый раз» — надпись кнопки, а просьбой было
    «заплати нить-связи 45» (круг 3 проверяющих, А29)."""
    by_trace = {t.trace_id: t for t in sess.turns}
    out: list[str] = []
    seen: set[str] = set()
    at = trace_id
    while at in by_trace and at not in seen and len(out) < 12:
        seen.add(at)
        out.append(hide_codes(by_trace[at].user_message or ""))
        state = store.turns.get(at)
        at = state.parent if state is not None else ""
    return list(reversed(out))


@router.get("/documents/{document_id}/iso")
async def iso_values(document_id: str, request: Request, authorization: str | None = Header(default=None)):
    """«Как это уйдёт в банк»: значения рядом с элементами pain.001 — только владельцу: в паспорте из маршрута их нет, там
    реквизиты обезличены (круг 3 проверяющих, А29). Документ читается у банка по пропуску человека."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    try:
        gw = svc.connector.gateway(ident.access_token, channel="agent", bank=ident.bank or None)
        doc = await gw.get_document(document_id)
        rows = pain001.mapping(doc)
    except (BankError, pain001.NotExportable):
        return _not_found()
    return {"values": {r.element: r.value for r in rows}}


@router.get("/documents/{document_id}/iso20022")
async def iso_file(document_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Платёж сообщением ISO 20022 pain.001 — файлом, для банка, который сам такой выгрузки не даёт (банк из ТЗ: в его
    API её нет). Документ читается у банка по пропуску человека и не меняется; кодов подписи в файле нет. Выгрузка
    учебная: то же сообщение, что у банков «Вежа» и «Брама», проходит ту же схему."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    try:
        gw = svc.connector.gateway(ident.access_token, channel="agent", bank=ident.bank or None)
        doc = await gw.get_document(document_id)
        xml = pain001.build(doc, now=svc.orchestrator.clock.now())
    except (BankError, pain001.NotExportable):
        return _not_found()
    name = f"pain001-{doc.number}.xml"
    return Response(content=xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})  # fmt: skip


__all__ = ["RECENT", "router"]

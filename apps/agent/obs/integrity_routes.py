"""Проверка целостности журнала (docs/15, раздел 3): кнопка на служебном экране журнала, адрес сервиса и правка
задним числом для показа на пульте сбоев.

    GET  /v1/journal/verify                 → одна строка: «1 248 записей, цепочка цела, последний якорь от …»
    POST /_service/journal/tamper {"action"} → «Подправить запись задним числом» | «Удалить запись» (только пульт)
    POST /_service/journal/restore          → «Вернуть как было» (только пульт)
    GET  /_service/journal/export           → весь журнал JSONL с отпечатками — для scripts/verify_journal.py
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Literal

import httpx
from fastapi import APIRouter, FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict

from apps.agent import texts
from apps.agent.obs.integrity import IntegrityReport, at_text
from apps.agent.obs.journal import Journal
from apps.agent.service_routes import _denied
from apps.common.settings import Settings

router = APIRouter(tags=["журнал"])
service = APIRouter(prefix="/_service/journal", tags=["служебное"])
HEADER = "X-Service-Key"
VERIFY_PAUSE_S = 3.0


class TamperBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["edit", "delete"]


def report_view(report: IntegrityReport) -> dict[str, Any]:
    """Итог одной строкой — для человека — и поля — для теста и экрана."""
    when = at_text(report.anchor.at) if report.anchor else None
    if report.ok:
        key = "journal_integrity.ok" if when else "journal_integrity.ok_no_anchor"
        line = texts.t(key, records=f"{report.records:,}".replace(",", " "), anchor_at=when or "")
    else:
        b = report.breach
        assert b is not None
        line = texts.t(f"journal_integrity.broken.{b.kind}", seq=str(b.seq), where=texts.t_or(
            f"journal_integrity.where.{b.detail}", b.detail))  # fmt: skip
    return {
        "ok": report.ok,
        "records": report.records,
        "last_seq": report.last_seq,
        "anchor_at": report.anchor.at if report.anchor else None,
        "anchors_checked": report.anchors_checked,
        "breach": {"seq": report.breach.seq, "kind": report.breach.kind} if report.breach else None,
        "duration_ms": report.duration_ms,
        "line": line,
        "note": texts.t("journal_integrity.note"),
    }


@router.get("/v1/journal/verify")
async def verify(request: Request, authorization: str | None = Header(default=None)):
    # пропуск проверяется по-настоящему: журнал большой, проходить его по просьбе кого попало нельзя
    from apps.agent.api import identify

    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    journal: Journal = request.app.state.agent.journal
    if not request.app.state.agent.settings.is_public:
        return report_view(await asyncio.to_thread(journal.verify))
    # на сайте одна проверка на всех за несколько секунд: сто гостей не заставят пройти журнал сто раз
    async with request.app.state.verify_lock:
        last = getattr(request.app.state, "verify_last", None)
        if last is None or time.monotonic() - last[0] > VERIFY_PAUSE_S:
            last = (time.monotonic(), report_view(await asyncio.to_thread(journal.verify)))
            request.app.state.verify_last = last
    return last[1]


@service.post("/tamper")
async def tamper(body: TamperBody, request: Request):
    denied = _denied(request)
    if denied is not None:
        return denied
    journal: Journal = request.app.state.agent.journal
    seq = await asyncio.to_thread(journal.tamper, body.action)
    return {"status": "ok", "seq": seq}


@service.post("/restore")
async def restore(request: Request):
    denied = _denied(request)
    if denied is not None:
        return denied
    journal: Journal = request.app.state.agent.journal
    return {"status": "ok", "restored": await asyncio.to_thread(journal.restore)}


@service.get("/export")
async def export(request: Request):
    denied = _denied(request)
    if denied is not None:
        return denied
    journal: Journal = request.app.state.agent.journal
    return PlainTextResponse("".join(journal.export_jsonl()), media_type="application/x-ndjson")


def connect_anchor_to_bank(journal: Journal, settings: Settings) -> None:
    """Вторая копия якоря — в базе банка (служебная точка банка, тот же служебный ключ, что у пульта сбоев).
    Запись — в отдельном потоке: журнал не ждёт банк; банк молчит — якорь в файле всё равно есть."""
    key = settings.service_key
    if not key:
        return
    url = f"{settings.bank_url}/_service/journal-anchors"

    def post(data: dict[str, Any]) -> None:
        def run() -> None:
            try:
                httpx.post(url, json=data, headers={HEADER: key}, timeout=2.0)
            except httpx.HTTPError:
                return

        threading.Thread(target=run, daemon=True).start()

    def read() -> dict[str, Any] | None:
        try:
            r = httpx.get(f"{url}/latest", headers={HEADER: key}, timeout=2.0)
        except httpx.HTTPError:
            return None
        return r.json() if r.status_code == 200 else None

    journal.anchor_sink = post
    journal.anchor_source = read


def install_integrity(app: FastAPI, journal: Journal, settings: Settings, *, connect_bank: bool) -> None:
    app.include_router(router)
    app.include_router(service)
    app.state.verify_lock = asyncio.Lock()
    if connect_bank:
        connect_anchor_to_bank(journal, settings)

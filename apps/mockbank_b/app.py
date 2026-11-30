"""Имитация банка Б: тот же по смыслу банк, но со своим API для партнёров — `/open-api/v2/…`.

Зачем: показать, что помощник не привязан к одному банку. Новый банк — новый адаптер; ядро помощника
(операции, политики, подтверждение, журнал, объяснение) не меняется ни на строку.

Как устроено:
- счета, документы и подпись ведёт то же ядро, что у банка А (`apps/mockbank/core.py`), но это другой банк: свой
  клиент и его дело (`seed_b.py`), свои комиссии, пределы, продукты, документы и обязательные поля (`variants.py`),
  свой каталог данных;
- интернет-банк (экраны) ходит во внутренние маршруты `/v1/…` — они у обоих банков одинаковые, потому что
  экраны у прототипа одни;
- помощник ходит только в `/open-api/v2/…`: другие адреса, имена полей, представление денег, статусы,
  конверт ответа и формат ошибок. Формат описан в `apps/common/bank_b_wire.py`.

Вход по демо-кнопке и «телефон» с кодами в API для партнёров не выставлены: это дело самого банка.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from apps.common import bank_b_wire as wire
from apps.common.bank import BankError, BankErrorCode
from apps.common.clock import Clock
from apps.common.settings import Settings, get_settings
from apps.mockbank.app import create_app as create_bank_app

DATA_NAME = "mockbank-b"  # каталог данных: HW_DATA_DIR/mockbank-b/
DB_NAME = "mockbank_b.sqlite"
VARIANT = "b"
# разделы банка, которых нет в API для партнёров: вход человека и его «телефон»
CLOSED_SECTIONS = ("/auth", "/phone")
PASS_HEADERS = ("content-type", "content-disposition", "retry-after")
METHODS = ["GET", "POST", "PATCH", "PUT", "DELETE"]


def _fault(code: BankErrorCode, message: str, status: int, **details: Any) -> JSONResponse:
    return JSONResponse(wire.error_to_b(BankError(code, message, details=details).to_wire()), status_code=status)


def install_open_api(app: FastAPI) -> None:
    """Добавить к приложению банка маршруты `/open-api/v2/…`: перевод запроса в язык ядра и ответа обратно."""
    transport = httpx.ASGITransport(app=app)

    async def open_api(request: Request) -> Response:
        inner_path = wire.path_from_b(request.url.path)
        if inner_path is None or inner_path.startswith(CLOSED_SECTIONS):
            return _fault(BankErrorCode.NOT_FOUND, "Нет такого маршрута", 404, entity="route")
        body: Any = None
        raw = await request.body()
        if raw:
            try:
                body = wire.from_b(json.loads(raw))
            except ValueError:
                return _fault(BankErrorCode.INVALID_REQUISITES, "Тело запроса — не JSON", 422, reason="format")
        params = wire.params_from_b(list(request.query_params.multi_items()))
        headers = wire.headers_from_b(dict(request.headers))
        async with httpx.AsyncClient(transport=transport, base_url="http://bank-b.internal") as client:
            inner = await client.request(
                request.method, "/v1" + inner_path, params=params, json=body, headers=headers, timeout=None
            )
        passed = {k: v for k, v in inner.headers.items() if k.lower() in PASS_HEADERS}
        if "application/json" not in inner.headers.get("content-type", ""):
            # файл (выписка, справка) или пустой ответ — как есть
            return Response(inner.content, status_code=inner.status_code, headers=passed)
        payload = inner.json() if inner.content else None
        out = wire.error_to_b(payload) if inner.status_code >= 400 else wire.ok_to_b(payload)
        passed.pop("content-type", None)
        return JSONResponse(out, status_code=inner.status_code, headers=passed)

    app.add_route(wire.BANK_B_PREFIX + "/{rest:path}", open_api, methods=METHODS, include_in_schema=False)


def create_app(settings: Settings | None = None, clock: Clock | None = None, *, db_path: str | Path | None = None,
               service_key: str | None = None, processing_delay_ms: int | None = None,
               today: date | None = None, variant: str | None = VARIANT) -> FastAPI:  # fmt: skip
    """`variant=None` — данные как у банка А: так набор сценариев (`evals/run.py --bank b`) сверяет те же числа."""
    settings = settings or get_settings()
    if db_path is None:
        db_path = settings.service_data_dir(DATA_NAME) / DB_NAME
    as_bank_b = settings.model_copy(update={"bank_name": settings.bank_b_name})
    app = create_bank_app(as_bank_b, clock, db_path=db_path, service_key=service_key,
                          processing_delay_ms=processing_delay_ms, today=today, variant=variant)  # fmt: skip
    app.title = f"{settings.bank_b_name} — API для партнёров (имитация)"
    app.description = "Имитация банка Б: свой клиент, свои продукты и правила, формат — /open-api/v2. Всё вымышлено."
    install_open_api(app)
    return app

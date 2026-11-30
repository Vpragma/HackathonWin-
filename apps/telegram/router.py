"""Подключение Telegram-бота к сервису помощника: маршруты привязки и фоновый опрос Telegram.

    POST   /v1/channels/telegram/link   (access) → {"code", "expires_at", "url"} — одноразовая ссылка привязки
    DELETE /v1/channels/telegram/link   (access) → {"unlinked": n} — отвязать все чаты этого клиента

Бот запускается, только если задан HW_TELEGRAM_TOKEN; без токена маршруты отвечают 503, а помощник работает как
обычно. Сообщения из Telegram идут в тот же POST /v1/chat помощника внутри процесса, с каналом telegram. Рядом с
опросом работает следящая задача — помощник пишет первым (apps/telegram/notify.py), выключатель HW_NOTIFY.
Подключение — одной строкой в apps/agent/app.py: `from apps.telegram import install; install(app)`.
"""

from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI, Header, Request
from fastapi.responses import JSONResponse

from apps.telegram.bot import CHANNEL, BankActions, Bot, Handler, TelegramApi, text
from apps.telegram.links import Binding, LinkStore
from apps.telegram.notify import Notifier
from apps.telegram.notify import enabled as notify_enabled

router = APIRouter(prefix="/v1/channels/telegram", tags=["telegram"])


@dataclass
class TelegramState:
    links: LinkStore
    bot: Bot | None
    stand: Any = None  # стенд для жюри (apps/telegram/stand.py), если включён HW_STAND
    notifier: Notifier | None = None  # помощник пишет первым (apps/telegram/notify.py)


stand_router = APIRouter(prefix="/v1/stand", tags=["stand"])


async def _stand_or_error(request: Request, authorization: str | None):
    """Табло стенда — для вошедшего в интернет-банк (ноутбук показа); стенд выключен — понятный отказ."""
    from apps.agent.api import identify

    if request.app.state.agent.settings.is_public:
        # сайт по ссылке: табло и QR — только сотруднику банка с правом на стенд; гостю и клиенту — нет
        admin = getattr(request.app.state, "admin", None)
        staff = admin.service.staff.who(authorization, admin.service.clock.now()) if admin is not None else None
        if staff is None or not staff.can("stand"):
            return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "what": ""}})
    else:
        ident = await identify(request, authorization)
        if isinstance(ident, JSONResponse):
            return ident
    state: TelegramState = request.app.state.telegram
    if state.stand is None:
        message = text("stand.off", "Стенд выключен.")
        return JSONResponse(status_code=404, content={"error": {"code": "STAND_OFF", "what": message}})
    return state


@stand_router.get("/board")
async def stand_board(request: Request, authorization: str | None = Header(default=None)):
    state = await _stand_or_error(request, authorization)
    if isinstance(state, JSONResponse):
        return state
    return await state.stand.board(state.bot.username if state.bot else None)


@stand_router.post("/code")
async def stand_rotate(request: Request, authorization: str | None = Header(default=None)):
    """«Выпустить новый код»: старый QR гаснет."""
    state = await _stand_or_error(request, authorization)
    if isinstance(state, JSONResponse):
        return state
    state.stand.rotate()
    return await state.stand.board(state.bot.username if state.bot else None)


@stand_router.post("/reset")
async def stand_reset(request: Request, authorization: str | None = Header(default=None)):
    """«Сбросить стенд»: клиенты стенда в банке, участники и счётчики; привязки участников снимаются."""
    state = await _stand_or_error(request, authorization)
    if isinstance(state, JSONResponse):
        return state
    await state.stand.reset()
    state.links.unlink_stand()
    return await state.stand.board(state.bot.username if state.bot else None)


def _disabled() -> JSONResponse:
    message = text("telegram.unavailable", "Telegram-бот не настроен.")
    return JSONResponse(status_code=503, content={"error": {"code": "TELEGRAM_DISABLED", "what": message}})


@router.post("/link")
async def link(request: Request, authorization: str | None = Header(default=None)):
    """Вошедший человек нажал «Привязать Telegram»: одноразовая ссылка на десять минут."""
    from apps.agent.api import identify

    state: TelegramState = request.app.state.telegram
    if state.bot is None:
        return _disabled()
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    from apps.agent.gateway.factory import CURRENT_BANK

    binding = Binding(ident.client_id, ident.user_label, ident.client_name, ident.access_token,
                      bank=CURRENT_BANK.get())  # fmt: skip
    code, expires = state.links.issue(binding, request.app.state.agent.clock.now())
    url = f"https://t.me/{state.bot.username}?start={code}" if state.bot.username else None
    return {"code": code, "expires_at": expires.isoformat(), "url": url}


@router.delete("/link")
async def unlink(request: Request, authorization: str | None = Header(default=None)):
    from apps.agent.api import identify

    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    return {"unlinked": request.app.state.telegram.links.unlink_client(ident.client_id)}


def agent_chat_for(app: FastAPI):
    """Вызов POST /v1/chat того же сервиса внутри процесса — тот же путь, что у чата в интернет-банке."""

    async def chat(access_token: str, message: str, session_id: str | None) -> tuple[int, Any]:
        body: dict[str, Any] = {"message": message, "channel": CHANNEL}
        if session_id:
            body["session_id"] = session_id
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agent", timeout=120) as client:
            resp = await client.post("/v1/chat", json=body, headers={"Authorization": f"Bearer {access_token}"})
        try:
            return resp.status_code, resp.json()
        except ValueError:
            return resp.status_code, None

    return chat


def bank_actions_for(app: FastAPI) -> BankActions:
    """Действия бота в банке от имени привязанного человека: тот же пропуск, канал telegram. Денег не двигают."""
    import secrets

    def gateway(binding: Binding):  # noqa: ANN202 — шлюз банка этого человека
        return app.state.agent.connector.gateway(binding.access_token, channel=CHANNEL, bank=binding.bank)

    async def link_phone(binding: Binding, chat_id: int) -> bool:
        return await gateway(binding).link_phone(chat_id, idempotency_key="tg_link_" + secrets.token_hex(8))

    async def revoke_codes(binding: Binding) -> int:
        return await gateway(binding).void_codes(idempotency_key="tg_revoke_" + secrets.token_hex(8))

    return BankActions(link_phone=link_phone, revoke_codes=revoke_codes)


def install(
    app: FastAPI,
    *,
    token: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    autostart: bool = True,
    stand: bool | None = None,
    stand_transport: httpx.AsyncBaseTransport | None = None,
    notify: bool | None = None,
) -> None:
    """Подключить бота к сервису помощника. Токен — из настроек (HW_TELEGRAM_TOKEN), если не передан явно."""
    settings = app.state.agent.settings
    if token is None and settings.telegram_token is not None:
        token = settings.telegram_token.get_secret_value() or None
    links = LinkStore()
    bot = None
    notifier = None
    if token:
        names = {"product_name": settings.product_name, "bank_name": settings.bank_name}
        stand_obj = None
        if settings.stand if stand is None else stand:
            from apps.telegram.stand import Stand, StandBank

            stand_obj = Stand(StandBank(settings.bank_url, settings.service_key, transport=stand_transport),
                              max_participants=settings.stand_max_participants,
                              cap_usd=settings.stand_budget_usd)  # fmt: skip
        api = TelegramApi(token, transport=transport)
        notifier = Notifier(on=notify_enabled(settings) if notify is None else notify, links=links, api=api,
                            agent=app.state.agent)  # fmt: skip
        handler = Handler(links, agent_chat_for(app), web_url=settings.web_url, names=names,
                          clock=app.state.agent.clock.now, bank=bank_actions_for(app), stand=stand_obj,
                          notify=notifier, journal=app.state.agent.journal)  # fmt: skip
        bot = Bot(api, handler)
    app.state.telegram = TelegramState(links=links, bot=bot, stand=bot.handler.stand if bot else None,
                                       notifier=notifier)  # fmt: skip
    app.include_router(router)
    app.include_router(stand_router)

    if bot is None or not autostart:  # без токена бота нет; в тестах опрос ведёт сам тест
        return
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(inner_app):
        async with original(inner_app) as state:
            stop = asyncio.Event()
            tasks = [asyncio.create_task(bot.run(stop))]
            if notifier.on:
                tasks.append(asyncio.create_task(notifier.run(stop)))
            try:
                yield state
            finally:
                stop.set()
                for task in tasks:
                    task.cancel()
                for task in tasks:
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await task
                await bot.api.aclose()

    app.router.lifespan_context = lifespan

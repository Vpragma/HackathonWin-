"""Сервис помощника: `create_app(settings=None, clock=None)` без глобального состояния — его берут тесты."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from fastapi import FastAPI

from apps.agent import texts
from apps.agent.admin.install import install_admin, install_talks
from apps.agent.api import router as chat_router
from apps.agent.client_talks import router as talks_router
from apps.agent.confirm.router import router as confirm_router
from apps.agent.confirm.service import ConfirmationService
from apps.agent.core.orchestrator import Orchestrator
from apps.agent.core.sessions import Identity, Store
from apps.agent.explain.views import install as install_views
from apps.agent.feedback import router as feedback_router
from apps.agent.gateway.factory import BankChoice, BankConnector
from apps.agent.gateway.memory import MemoryBank
from apps.agent.gateway.payee_registry import HttpPayeeRegistry, LocalPayeeRegistry, PayeeRegistry
from apps.agent.guests import Guests
from apps.agent.llm.base import LLMProvider
from apps.agent.llm.factory import make_provider
from apps.agent.obs.integrity_routes import install_integrity, report_view
from apps.agent.obs.journal import Journal
from apps.agent.service_routes import router as service_router
from apps.agent.sign_all import router as sign_all_router
from apps.agent.tools.registry import Registry, build_registry
from apps.common.agent_response import AgentErrorCode
from apps.common.clock import Clock, SystemClock
from apps.common.settings import Settings, get_settings, is_testing


@dataclass
class AgentService:
    settings: Settings
    clock: Clock
    journal: Journal
    connector: BankConnector
    registry: Registry
    store: Store
    orchestrator: Orchestrator
    guests: Guests
    identities: dict[str, Identity] = field(default_factory=dict)


def _unknown_bank() -> dict:
    info = texts.error_info(AgentErrorCode.BAD_REQUEST.value, reason="unknown_bank")
    return {"error": info.model_dump(mode="json")}


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
    *,
    provider: LLMProvider | None = None,
    llm: LLMProvider | None = None,
    journal: Journal | None = None,
    memory_bank: MemoryBank | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    bank_transport: httpx.AsyncBaseTransport | None = None,
    bank_b_transport: httpx.AsyncBaseTransport | None = None,
    bank_tz_transport: httpx.AsyncBaseTransport | None = None,
    read_backoff_s: tuple[float, ...] = (0.2, 0.6),
    payee_registry: PayeeRegistry | None = None,
) -> FastAPI:
    """Сервис помощника. `llm` — подменённая модель (стенд сценариев), `memory_bank` — банк в памяти,
    `bank_transport` — транспорт httpx к банку А внутри процесса (тесты без сети)."""
    settings = settings or get_settings()
    provider = provider or llm
    transport = transport or bank_transport
    if memory_bank is not None and settings.bank_adapter != "memory":
        settings = settings.model_copy(update={"bank_adapter": "memory"})
    clock = clock or SystemClock()
    journal = journal or Journal.for_settings(settings, clock=clock)
    connector = BankConnector(
        settings, memory_bank=memory_bank, transport=transport, transport_b=bank_b_transport,
        transport_tz=bank_tz_transport, clock=clock,
    )  # fmt: skip
    store = Store()
    store.assistant_enabled = settings.assistant_enabled
    if payee_registry is None:
        # Реестры для проверки получателя: по сети — сервис `apps/registry`; в тестах и с банком в памяти — те же
        # записи той же функцией, без сети.
        local = settings.bank_adapter == "memory" or is_testing()
        payee_registry = LocalPayeeRegistry(clock) if local else HttpPayeeRegistry(settings.registry_url)
    registry = build_registry()

    def system_event(payload: dict) -> None:
        journal.emit(trace_id="system", session_id="system", user="system", **payload)

    provider = provider or make_provider(settings, on_event=system_event)
    orchestrator = Orchestrator(
        settings=settings,
        clock=clock,
        journal=journal,
        provider=provider,
        registry=registry,
        connector=connector,
        store=store,
        read_backoff_s=read_backoff_s,
        payee_registry=payee_registry,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # журнал проверяется при запуске сервиса (docs/15, раздел 3, пункт 6): итог — событием журнала
        report = await asyncio.to_thread(journal.verify)
        view = report_view(report)
        journal.emit(trace_id="system", session_id="system", user="system", actor="system", event="verification",
                     tool="journal_integrity", status="ok" if report.ok else "error",
                     error_code=None if report.ok else "JOURNAL_BROKEN", result_brief=view["line"])  # fmt: skip
        yield
        await connector.aclose()
        await payee_registry.aclose()

    app = FastAPI(title=f"{settings.product_name}: сервис помощника", version="1.0", lifespan=lifespan)
    app.state.agent = AgentService(
        settings=settings,
        clock=clock,
        journal=journal,
        connector=connector,
        registry=registry,
        store=store,
        orchestrator=orchestrator,
        guests=Guests(settings, clock),
    )
    # банк запроса — из заголовка X-Bank (пункт 3.8); неизвестный — отказ 400, а не банк по умолчанию
    app.add_middleware(BankChoice, known=connector.known_names, refusal=_unknown_bank)
    app.state.confirm = ConfirmationService(connector, journal, store)
    app.state.connector = connector
    app.state.llm = provider
    app.include_router(chat_router)
    app.include_router(confirm_router)
    install_views(app)  # паспорт платежа, «Почему так?», выгрузка журнала — зона devops (Р-46)
    app.include_router(service_router)  # выключатель помощника: только по служебному ключу
    app.include_router(feedback_router)  # оценка ответа и разговор с сотрудником банка (docs/20, часть 2)
    app.include_router(talks_router)  # недавние разговоры, новости от сотрудника, слова человека дословно
    app.include_router(sign_all_router)  # «Если подписать все: на счёте останется …»
    install_admin(app, app.state.agent, transport=transport)  # пульт банка: только для пропуска сотрудника
    install_talks(app, app.state.agent, transport=transport)  # оценка и «позвать сотрудника» — и там, где пульта нет
    # целостность журнала: проверка, якорь в банке, правка задним числом для пульта (docs/15, раздел 3)
    install_integrity(app, journal, settings, connect_bank=settings.bank_adapter != "memory" and not is_testing())
    # бот Telegram (docs/15, раздел 2): только с HW_TELEGRAM_TOKEN и не в тестах — тесты подключают бота сами.
    # Опрашивает бота одно место: на сайте — сервер, дома — только если человек включил (docs/21, раздел 1.4).
    if settings.telegram_token is not None and settings.telegram_bot_on and not is_testing():
        from apps.telegram import install as install_telegram

        install_telegram(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app

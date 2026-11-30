"""Подключение пульта банка к сервису помощника (docs/20, часть 1).

Пульт живёт в том же процессе, что и помощник: настройки читаются ядром на каждом ходу, поэтому изменённое действует
сразу и во всех каналах. На сайте по ссылке (docs/21) пульт есть, только если заданы пароли сотрудников, и вход — по
паролю; без паролей (и в режиме «попробуйте сами») пульта нет вовсе: маршруты отвечают 404.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from fastapi import FastAPI

from apps.agent.admin import handoff as handoff_module
from apps.agent.admin.bank import BankServiceError, BankServicePoint
from apps.agent.admin.exam import Exams
from apps.agent.admin.handoff import Handoff, HandoffStore
from apps.agent.admin.routes import admin_error, bank_error, router
from apps.agent.admin.service import AdminError, AdminService
from apps.agent.admin.state import AdminState
from apps.agent.admin.stats import Stats
from apps.agent.privacy.labeler import user_label
from apps.common.gate import Gate
from apps.common.settings import is_testing

if TYPE_CHECKING:
    from apps.agent.app import AgentService


@dataclass
class Admin:
    agent: AgentService
    service: AdminService
    stats: Stats
    exams: Exams
    handoffs: HandoffStore
    bank: BankServicePoint
    app: FastAPI
    testing: bool = False
    gate: Gate = field(default_factory=Gate)  # пауза после неверных паролей сотрудников

    # --- имена для пульта: в журнале только метки ----------------------------------------------------------------
    def names(self) -> dict[str, dict[str, str]]:
        out = {i.user_label: {"client_id": i.client_id, "name": i.client_name} for i in self.agent.identities.values()}
        return {**self._known, **out}

    _known: dict[str, dict[str, str]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self._known = {}

    async def clients(self, used: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        """Клиенты банка: список даёт банк, остальное — журнал и память сервиса. Банк молчит — те, кто уже писал."""
        try:
            for c in await self.bank.clients():
                self._known[user_label(c["id"])] = {"client_id": c["id"], "name": c["name"], "profile": c.get("profile", "")}
        except BankServiceError:
            pass
        links: dict[str, int] = {}
        telegram = getattr(self.app.state, "telegram", None)
        if telegram is not None:
            links = telegram.links.by_client()
        out = []
        for user, who in self.names().items():
            stat = used.get(user, {"turns": 0, "conversations": 0, "last_at": None})
            out.append({
                "user": user, "client_id": who["client_id"], "name": who["name"], "telegram": links.get(who["client_id"], 0),
                "stand": str(who.get("profile", "")).startswith("stand"), **stat,
                "enabled": not self.service.controls.client_off(who["client_id"]) and self.agent.store.assistant_on(who["client_id"]),
            })  # fmt: skip
        return sorted(out, key=lambda c: (-(c["turns"] or 0), c["name"]))

    # --- обращения ---------------------------------------------------------------------------------------------------
    def note(self, item: Handoff, what: str) -> None:
        self.agent.journal.emit(
            trace_id="handoff", session_id=item.session_id, user=item.user, actor="system", event="handoff", tool=what,
            input={"handoff": item.id, "messages": len(item.messages)}, result_brief=what,
        )  # fmt: skip

    def handoff_view(self, session_id: str, after: int = 0) -> dict[str, Any] | None:
        item = self.handoffs.last_of_session(session_id)
        if item is None:
            return None
        return {"id": item.id, "status": item.status, "operator": item.operator_name, "at": item.at.isoformat(),
                "messages": handoff_module.messages(item, after)}  # fmt: skip


def install_admin(
    app: FastAPI, agent: AgentService, *, transport: httpx.AsyncBaseTransport | None = None, path: Path | None = None
) -> Admin | None:
    settings = agent.settings
    if not settings.admin_console or (settings.is_public and not settings.has_staff_passwords):
        return None  # чужие люди в одном запуске: без паролей пульта банка в нём быть не должно
    if path is None and not is_testing():
        path = settings.service_data_dir("agent") / "admin.db"
    state = AdminState(path)
    service = AdminService(
        settings=settings, clock=agent.clock, journal=agent.journal, state=state, controls=agent.orchestrator.controls,
        orchestrator=agent.orchestrator,
    )  # fmt: skip
    work_dir = settings.data_dir / "agent" / "exams"
    http_bank = settings.bank_adapter == "a" and (transport is not None or not is_testing())
    admin = Admin(
        agent=agent, service=service, stats=Stats(agent.journal, agent.clock, agent.registry, lambda: admin.names()),
        exams=Exams(settings, state, agent.clock, work_dir), handoffs=HandoffStore(),
        bank=BankServicePoint(settings.bank_url, settings.service_key, transport, enabled=http_bank), app=app, testing=is_testing(),
    )  # fmt: skip
    if service.controls.get("model.name") != current_model(settings) and "model.name" in state.settings():
        service.rebuild_model()  # модель, выбранная в пульте, переживает перезапуск
    app.state.admin = admin
    agent.orchestrator.admin = admin
    app.include_router(router)
    app.add_exception_handler(AdminError, admin_error)
    app.add_exception_handler(BankServiceError, bank_error)
    return admin


def current_model(settings: Any) -> str:
    """Какая модель отвечает по настройкам запуска — до выбора в пульте."""
    kind = settings.effective_llm_provider
    if kind == "claude":
        return settings.llm_model
    return {"gigachat": "gigachat", "openai_compat": "local"}.get(kind, "stub")

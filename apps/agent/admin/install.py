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
from apps.agent.admin.guests import GuestTalks, is_guest
from apps.agent.admin.handoff import Handoff, HandoffStore
from apps.agent.admin.routes import admin_error, bank_error, router
from apps.agent.admin.service import AdminError, AdminService
from apps.agent.admin.state import AdminState
from apps.agent.admin.stats import Stats
from apps.agent.privacy.labeler import user_label
from apps.common.bank import BankError
from apps.common.gate import Gate
from apps.common.settings import is_testing

if TYPE_CHECKING:
    from apps.agent.app import AgentService
    from apps.agent.core.sessions import Identity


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
    other_banks: list[BankServicePoint] = field(default_factory=list)  # остальные банки этого запуска

    @property
    def banks(self) -> list[BankServicePoint]:
        return [self.bank, *self.other_banks]

    async def document_states(self, ids: list[str], owner: str = "") -> dict[str, dict[str, Any]]:
        """Что с документами сейчас — по ответу банка: клиент отменил или подписал их, и помощник об этом не знает. Банк не
        ответил — пусто: сотруднику честнее «статус неизвестен», чем «ждёт подписи» (круг 3 проверяющих, А33)."""
        out: dict[str, dict[str, Any]] = {}
        if owner.split("~", 1)[0].endswith("-tz"):
            ident = next((i for i in self.agent.identities.values() if i.client_id == owner and i.bank == "tz"), None)
            if ident is not None and ids:
                gw = self.agent.connector.gateway(ident.access_token, bank="tz", channel="admin")
                for doc_id in dict.fromkeys(ids):
                    try:
                        doc = await gw.get_document(doc_id)
                    except BankError:
                        continue
                    status = "AWAITING_SIGNATURE" if doc.status.value == "DRAFT" and doc.details.get("ready_to_sign") else doc.status.value
                    out[doc_id] = {"id": doc_id, "status": status,
                                   "at": doc.updated_at.isoformat() if doc.updated_at else None,
                                   "signed_at": next((step.at.isoformat() for step in doc.status_history
                                                      if step.status.value in ("SIGNED", "ACCEPTED")), None)}
            return out
        for bank in self.banks:
            missing = [i for i in ids if i and i not in out]
            if not missing:
                break
            try:
                out.update({row["id"]: row for row in await bank.documents(missing)})
            except BankServiceError:
                continue
        return out

    async def signatures(self) -> dict[str, int] | None:
        """«Денег ушло без подписи» — по данным банков, сколько бы их ни было. Ни один не ответил — числа нет: «0» с потолка
        здесь хуже, чем ничего; промолчал один — об этом сказано рядом с числом (пробное жюри 01.12)."""
        total, silent = {"executed": 0, "unsigned_out": 0}, 0
        tz = self.agent.connector.http_tz
        if tz is not None:
            try:
                response = await tz.get("/_service/signatures", headers={"X-Service-Key": self.agent.settings.service_key or ""})
                response.raise_for_status()
                got = response.json()
                return {**{k: int(got[k]) for k in total}, "silent": 0}
            except httpx.HTTPError:
                return None
        for bank in self.banks:
            try:
                got = await bank.signatures()
            except BankServiceError:
                silent += 1
            else:
                total = {k: n + int(got[k]) for k, n in total.items()}
        return {**total, "silent": silent} if silent < len(self.banks) else None

    # --- имена для пульта: в журнале только метки ----------------------------------------------------------------
    def names(self) -> dict[str, dict[str, str]]:
        out = {i.user_label: {"client_id": i.client_id, "name": i.client_name} for i in self.agent.identities.values()}
        # удалённый гость остаётся в журнале под своим именем «Гость 12»
        return {**{user: {"client_id": "", "name": name} for user, name in self._seen.items()}, **self._known, **out}

    _known: dict[str, dict[str, str]] = None  # type: ignore[assignment]
    _seen: dict[str, str] = None  # type: ignore[assignment]  # гости, которые писали: метка → имя

    def __post_init__(self) -> None:
        self._known = {}
        self._seen = self.service.state.guests()
        self.guests = GuestTalks(self.stats, self.service.state, self.full_answer)

    async def clients(self, used: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        """Клиенты банка: список даёт банк, остальное — журнал и память сервиса. Банк молчит — те, кто уже писал."""
        tz = self.agent.connector.http_tz
        if tz is not None:
            try:
                response = await tz.get("/internal/v1/clients")
                response.raise_for_status()
                for row in response.json():
                    cid = f"{row['id']}-tz"
                    self._known[user_label(cid)] = {"client_id": cid, "name": row["name"]}
            except httpx.HTTPError:
                pass
        else:
            try:
                for c in await self.bank.clients():
                    self._known[user_label(c["id"])] = {"client_id": c["id"], "name": c["name"], "profile": c.get("profile", "")}
            except BankServiceError:
                pass
        links: dict[str, int] = {}
        telegram = getattr(self.app.state, "telegram", None)
        if telegram is not None:
            links = telegram.links.by_client()
        out, guests = [], self._seen
        for user, who in self.names().items():
            stat = used.get(user, {"turns": 0, "conversations": 0, "last_at": None})
            out.append({
                "user": user, "client_id": who["client_id"], "name": who["name"], "telegram": links.get(who["client_id"], 0),
                "stand": str(who.get("profile", "")).startswith("stand"),
                "guest": user in guests, **stat,
                "enabled": not self.service.controls.client_off(who["client_id"]) and self.agent.store.assistant_on(who["client_id"]),
            })  # fmt: skip
        return sorted(out, key=lambda c: (-(c["turns"] or 0), c["name"]))

    # --- гости сайта (docs/21, раздел 1.3) -----------------------------------------------------------------------
    def saw(self, ident: Identity) -> None:
        """Клиент пишет помощнику. Гостя запоминаем: банк удалит его через сутки, а разговоры нужны для тренировки."""
        if ident.user_label not in self._seen and is_guest(ident.client_id):
            self._seen[ident.user_label] = ident.client_name
            self.service.state.saw_guest(ident.user_label, ident.client_name, self.service.clock.now().isoformat())

    def known_guests(self) -> dict[str, str]:
        """Гости сайта, которые писали помощнику: метка → имя."""
        return dict(self._seen)

    def full_answer(self, trace_id: str) -> str:
        """Ответ целиком, с метками вместо имён, пока ход в памяти сервиса."""
        from apps.agent.privacy.labeler import scrub

        state = self.agent.store.turns.get(trace_id)
        if state is None or state.response is None:
            return ""
        sess = self.agent.store.sessions.get(state.session_id)
        return str(scrub(state.response.summary, sess.labeler if sess is not None else None))

    # --- обращения ---------------------------------------------------------------------------------------------------
    def note(self, item: Handoff, what: str) -> None:
        self.agent.journal.emit(
            trace_id="handoff", session_id=item.session_id, user=item.user, actor="system", event="handoff", tool=what,
            input={"handoff": item.id, "messages": len(item.messages)}, result_brief=what,
        )  # fmt: skip

    async def push(self, item: Handoff, text: str) -> bool:
        """Разговор идёт в Telegram — слова сотрудника приходят в тот же чат: окно у клиента одно. Подписать там по-прежнему
        нельзя. Бот не отвечает — не беда: то же самое клиент видит в интернет-банке."""
        telegram = getattr(self.app.state, "telegram", None)
        bot = getattr(telegram, "bot", None)
        if item.channel != "telegram" or bot is None:
            return False
        sent = False
        for chat_id in telegram.links.chats_of(item.client_id, item.session_id):
            try:
                await bot.api.send_message(chat_id, text)
                sent = True
            except Exception:  # noqa: BLE001, S112 — сбой Telegram не должен ронять ответ сотрудника
                continue
        return sent

    def handoff_view(self, session_id: str, after: int = 0) -> dict[str, Any] | None:
        item = self.handoffs.last_of_session(session_id)
        if item is None:
            return None
        out = handoff_module.client_view(item, after)
        item.mark_seen()
        if not after:
            # разговор открыт заново: прежние разговоры с сотрудником встают в ленте на свои места
            past = self.handoffs.past_of_session(session_id)
            out["past"] = [handoff_module.client_view(h) for h in past]
            for h in past:
                h.mark_seen()
        return out


def install_admin(
    app: FastAPI, agent: AgentService, *, transport: httpx.AsyncBaseTransport | None = None, path: Path | None = None
) -> Admin | None:
    settings = agent.settings
    if not settings.admin_console or (settings.staff_password_needed and not settings.has_staff_passwords):
        return None  # чужие люди в одном запуске: без паролей пульта банка в нём быть не должно
    if path is None and not is_testing():
        path = settings.service_data_dir("agent") / "admin.db"
    admin = _install_state(app, agent, transport, path)
    app.include_router(router)
    app.add_exception_handler(AdminError, admin_error)
    app.add_exception_handler(BankServiceError, bank_error)
    return admin


def install_talks(app: FastAPI, agent: AgentService, *, transport: httpx.AsyncBaseTransport | None = None) -> Admin | None:
    """Пульта в этом запуске нет (сайт без паролей сотрудников), а оценить ответ и позвать сотрудника клиент может:
    состояние пульта есть, его маршрутов нет — `/v1/admin/*` отвечает 404, войти сотрудником некуда."""
    if getattr(app.state, "admin", None) is not None or not agent.settings.admin_console:
        return None
    path = None if is_testing() else agent.settings.service_data_dir("agent") / "admin.db"
    return _install_state(app, agent, transport, path)


def _install_state(app: FastAPI, agent: AgentService, transport: httpx.AsyncBaseTransport | None, path: Path | None) -> Admin:
    settings = agent.settings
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
    if http_bank and transport is None:  # второй банк живёт рядом: выключатель гостей действует в обоих
        admin.other_banks.append(BankServicePoint(settings.bank_b_url, settings.service_key))
    if service.controls.get("model.name") != current_model(settings) and "model.name" in state.settings():
        service.rebuild_model()  # модель, выбранная в пульте, переживает перезапуск
    app.state.admin = admin
    agent.orchestrator.admin = admin
    return admin


def current_model(settings: Any) -> str:
    """Какая модель отвечает по настройкам запуска — до выбора в пульте."""
    kind = settings.effective_llm_provider
    if kind == "claude":
        return settings.llm_model
    return {"gigachat": "gigachat", "openai_compat": "local"}.get(kind, "stub")

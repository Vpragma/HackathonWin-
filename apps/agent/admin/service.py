"""Служба пульта банка: изменения настроек, «четыре глаза», модель, тексты, действия сотрудников в журнале (docs/20, ч. 1).

- Изменение проверяется и либо действует сразу, либо ждёт второго сотрудника с другой ролью (опасные изменения).
- Каждое действие сотрудника — событие `staff_action` в общем журнале с защитой от правки: кто, когда, что было и стало.
- Пульт не подписывает и не видит кодов: ни модуля подтверждения, ни пропусков клиента здесь нет.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.admin.controls import OP_KEY_RE, Controls, Setting, SettingError
from apps.agent.admin.staff import Staff, StaffStore
from apps.agent.admin.state import AdminState, new_id
from apps.agent.obs.journal import Journal
from apps.common.clock import Clock
from apps.common.settings import ALLOWED_CLAUDE_MODELS, Settings

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator

TEXT_PREFIX = "text."
NOT_EDITABLE = ("_meta", "admin", "_about")  # служебные разделы текстов: их из пульта не правят


class AdminError(Exception):
    def __init__(self, code: str, status: int = 400, message: str | None = None) -> None:
        self.code, self.status = code, status
        self.message = message or texts.t_or(f"admin.errors.{code}", code)
        super().__init__(self.message)


@dataclass
class Outcome:
    change: dict[str, Any]
    applied: bool


class AdminService:
    def __init__(
        self,
        *,
        settings: Settings,
        clock: Clock,
        journal: Journal,
        state: AdminState,
        controls: Controls,
        orchestrator: Orchestrator | None = None,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.journal = journal
        self.state = state
        self.controls = controls
        self.orchestrator = orchestrator
        self.staff = StaffStore()
        saved = state.settings()
        controls.load({k: v for k, v in saved.items() if not k.startswith(TEXT_PREFIX)})
        texts.set_overrides({k[len(TEXT_PREFIX):]: v for k, v in saved.items() if k.startswith(TEXT_PREFIX)})

    # --- журнал действий сотрудников -----------------------------------------------------------------------
    def log(self, staff: Staff, action: str, *, data: dict[str, Any] | None = None, trace_id: str = "staff", status: str = "ok",
            **values: Any) -> None:  # fmt: skip
        role = texts.t(f"admin.roles.{staff.role.value}")
        self.journal.emit(
            trace_id=trace_id, session_id="staff", user=staff.id, actor="staff", event="staff_action", tool=action,
            input=data, status=status, result_brief=f"{role}: {texts.t(f'admin.actions.{action}', **values)}",
        )  # fmt: skip

    def need(self, staff: Staff, right: str) -> None:
        if not staff.can(right):
            raise AdminError("FORBIDDEN", 403)

    # --- изменения настроек ------------------------------------------------------------------------------------
    def title(self, setting: Setting) -> str:
        m = OP_KEY_RE.match(setting.key)
        if m is not None and self.orchestrator is not None:
            op = self.orchestrator.registry.get(m.group(1))
            return texts.t(f"admin.settings.op_titles.{m.group(2)}", operation=op.title if op else m.group(1))
        if setting.key.startswith(TEXT_PREFIX):
            return texts.t("admin.settings.text_title", name=setting.key[len(TEXT_PREFIX):])
        return setting.title

    def change(self, staff: Staff, key: str, value: Any) -> Outcome:
        """Изменить настройку. Опасное — только предложить: вступит в силу после второго сотрудника с другой ролью."""
        setting = self.controls.setting(key)
        if setting is None:
            raise AdminError("UNKNOWN_SETTING", 404)
        self.need(staff, setting.right)
        try:
            after = setting.parse(value)
        except SettingError as err:
            raise AdminError("BAD_VALUE", 422, str(err)) from err
        before = self.controls.get(key)
        if before == after:
            raise AdminError("SAME_VALUE", 409)
        if key == "model.name" and after not in self.ready_models():
            raise AdminError("MODEL_NOT_READY", 409)
        danger = setting.danger(before, after)
        if danger and any(c["key"] == key for c in self.state.changes(status="pending")):
            raise AdminError("PENDING_EXISTS", 409)
        row = self._row(staff, setting.section, key, self.title(setting), setting.show(before), setting.show(after), after, danger)
        self.state.add_change(row)
        action = "ask_second" if danger else "change"
        self.log(staff, action, data={"key": key}, title=row["title"], before=row["before"], after=row["after"])
        if not danger:
            self._apply(key, after)
        return Outcome(row, not danger)

    def _row(self, staff: Staff, section: str, key: str, title: str, before: str, after: str, value: Any, danger: bool) -> dict[str, Any]:
        return {
            "id": new_id("chg"), "at": self.clock.now().isoformat(), "by_id": staff.id, "by_role": staff.role.value,
            "section": section, "key": key, "title": title, "before": before, "after": after, "value": value,
            "status": "pending" if danger else "applied", "danger": danger,
        }  # fmt: skip

    def decide(self, staff: Staff, change_id: str, accept: bool) -> dict[str, Any]:
        """Второй из «четырёх глаз»: другой человек и другая роль. Отозвать своё предложение может и автор."""
        row = self.state.change(change_id)
        if row is None:
            raise AdminError("NOT_FOUND", 404)
        if row["status"] != "pending":
            raise AdminError("ALREADY_DECIDED", 409)
        own = row["by_id"] == staff.id
        if accept or not own:
            self.need(staff, "confirm")
        if accept and own:
            raise AdminError("SELF_CONFIRM", 403)
        if accept and row["by_role"] == staff.role.value:
            raise AdminError("SAME_ROLE", 403)
        if not self.state.decide(
            change_id, "applied" if accept else "rejected", staff.id, staff.role.value, self.clock.now().isoformat()
        ):
            raise AdminError("ALREADY_DECIDED", 409)
        action = "confirm" if accept else "reject"
        self.log(staff, action, data={"key": row["key"], "change": change_id}, title=row["title"], before=row["before"], after=row["after"])
        if accept:
            self._apply(row["key"], row["value"])
        return self.state.change(change_id) or row

    def _apply(self, key: str, value: Any) -> None:
        self.controls.put(key, value)
        self.state.put(key, value)
        if key.startswith("model."):
            self.rebuild_model()

    # --- модель ------------------------------------------------------------------------------------------------
    def ready_models(self) -> list[str]:
        """Какие модели можно включить в этом запуске: настроены в `.env` и запуску разрешена настоящая модель."""
        from apps.agent.llm.factory import ca_file

        s = self.settings
        out: list[str] = []
        if s.live_llm_allowed and s.has_claude_key:
            out += list(ALLOWED_CLAUDE_MODELS)
        key = s.gigachat_auth_key
        if s.live_llm_allowed and key is not None and key.get_secret_value().strip() and ca_file(s) is not False:
            out.append("gigachat")
        if s.live_llm_allowed and (s.openai_compat_url or "").strip() and (s.openai_compat_model or "").strip():
            out.append("local")
        out.append("stub")
        return out

    def model_settings(self) -> Settings:
        """Настройки запуска с выбором из пульта. Ключи не трогаются: пульт их не видит и не хранит."""
        from decimal import Decimal

        name = self.controls.get("model.name")
        update: dict[str, Any] = {"llm_budget_usd": min(Decimal(str(self.controls.get("model.budget_usd"))), self.settings.llm_budget_usd)}
        if name == "stub":
            update["llm_provider"] = "stub"
        elif name in ALLOWED_CLAUDE_MODELS:
            update |= {"llm_provider": "claude", "llm_model": name}
        elif name == "gigachat":
            update["llm_provider"] = "gigachat"
        elif name == "local":
            update["llm_provider"] = "openai_compat"
        return self.settings.model_copy(update=update)

    def rebuild_model(self) -> None:
        if self.orchestrator is None:
            return
        from apps.agent.llm.factory import make_provider

        def note(payload: dict[str, Any]) -> None:
            self.journal.emit(trace_id="system", session_id="system", user="system", **payload)

        self.orchestrator.provider = make_provider(self.model_settings(), on_event=note)

    # --- тексты --------------------------------------------------------------------------------------------------
    def text_rows(self) -> list[dict[str, Any]]:
        """Все строки ответов помощника: ключ, исходный текст, правка."""
        saved = {k[len(TEXT_PREFIX):]: v for k, v in self.state.settings().items() if k.startswith(TEXT_PREFIX)}
        out: list[dict[str, Any]] = []

        def walk(node: Any, path: str) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    if k.startswith("_") or (not path and k in NOT_EDITABLE):
                        continue
                    walk(v, f"{path}.{k}" if path else k)
            elif isinstance(node, str):
                out.append({"key": path, "text": node, "override": saved.get(path)})

        walk(texts.base(), "")
        return out

    def set_text(self, staff: Staff, key: str, value: str | None) -> dict[str, Any]:
        """Правка шаблона ответа. Подстановки должны остаться прежними: иначе на экране окажется «{amount}»."""
        self.need(staff, "texts")
        row = next((r for r in self.text_rows() if r["key"] == key), None)
        if row is None:
            raise AdminError("NOT_FOUND", 404)
        before = row["override"] or row["text"]
        after = row["text"] if value is None else value.strip()
        if not after or len(after) > 2000 or sorted(set(_holes(after))) != sorted(set(_holes(row["text"]))) or "<" in after:
            raise AdminError("BAD_TEXT", 422)
        if before == after:
            raise AdminError("SAME_VALUE", 409)
        full = TEXT_PREFIX + key
        change = self._row(staff, "texts", full, texts.t("admin.settings.text_title", name=key), before, after, after, False)
        self.state.add_change(change)
        if after == row["text"]:
            self.state.drop(full)
        else:
            self.state.put(full, after)
        saved = {k[len(TEXT_PREFIX):]: v for k, v in self.state.settings().items() if k.startswith(TEXT_PREFIX)}
        texts.set_overrides(saved)
        self.log(staff, "text", data={"key": key}, name=key)
        return change

    # --- клиенты ---------------------------------------------------------------------------------------------------
    def switch_client(self, staff: Staff, client_id: str, enabled: bool) -> Outcome:
        self.need(staff, "clients")
        off = list(self.controls.get("clients.disabled") or [])
        wanted = [c for c in off if c != client_id] if enabled else sorted({*off, client_id})
        return self.change(staff, "clients.disabled", wanted)

    # --- что видит экран ------------------------------------------------------------------------------------------
    def view(self, setting: Setting) -> dict[str, Any]:
        value = self.controls.get(setting.key)
        return {
            "key": setting.key, "title": self.title(setting), "section": setting.section, "value": value,
            "shown": setting.show(value), "default": setting.default,
            "pending": next((c for c in self.state.changes(status="pending") if c["key"] == setting.key), None),
        }  # fmt: skip

    def person(self, staff_id: str | None) -> dict[str, str] | None:
        staff = self.staff.by_id(staff_id or "")
        if staff is None:
            return None
        return {"id": staff.id, "name": staff.name, "role": staff.role.value, "role_title": texts.t(f"admin.roles.{staff.role.value}")}

    def change_view(self, row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "by": self.person(row["by_id"]), "second": self.person(row.get("second_id"))}

    def can_confirm(self, staff: Staff, row: dict[str, Any]) -> bool:
        return staff.can("confirm") and row["by_id"] != staff.id and row["by_role"] != staff.role.value


def _holes(template: str) -> list[str]:
    return texts.PLACEHOLDER_RE.findall(template)


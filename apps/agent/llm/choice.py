"""Выбор модели посетителем: чип в шапке помощника банка из ТЗ («ИИ», «Запасной ИИ», «Правила»). Названий моделей
и поставщиков клиент не видит (запись 07:30, блок 1) — они только в пульте сотрудника.

Выбор действует только на реплики этого посетителя: экран присылает его с каждой репликой, общий провайдер не меняется.
Общий выбор — в пульте; если банк там включил встроенные правила, посетитель модель не включает. Контур банка и
предохранитель расхода действуют как обычно: модель посетителя проходит те же обёртки, что и общая.
"""

from __future__ import annotations

from typing import Any

from apps.agent.llm import contour
from apps.agent.llm.claude import ClaudeProvider
from apps.agent.llm.factory import ca_file, make_provider
from apps.agent.llm.gigachat import GigaChatProvider
from apps.common.settings import Settings

KINDS = ("claude", "gigachat", "rules")
TITLES = {"claude": "ИИ", "gigachat": "Запасной ИИ", "rules": "Правила"}
BANKS = contour.CLOSED_BANKS  # чип есть только у помощника банка из ТЗ; у своих банков модель одна на всех


def kind_of(provider: Any) -> str:
    """Что за модель отвечает: вид для чипа. Местная модель своего вида не имеет — показывается её имя."""
    model = contour.innermost(provider)
    if isinstance(model, GigaChatProvider):
        return "gigachat"
    if isinstance(model, ClaudeProvider):
        return "claude"
    return "rules" if str(getattr(provider, "name", "")).startswith(("stub", "replay")) else "other"


class ModelChoice:
    def __init__(self, settings: Settings, rules: Any, on_event: Any = None) -> None:
        self.settings = settings
        self.rules = rules
        self.on_event = on_event
        self._built: dict[str, Any] = {}

    def ready(self, kind: str) -> bool:
        s = self.settings
        if kind == "rules":
            return True
        if not s.live_llm_allowed or s.llm_mode != "live":
            return False
        if kind == "claude":
            return s.has_claude_key
        key = s.gigachat_auth_key
        return kind == "gigachat" and bool(key and key.get_secret_value().strip()) and ca_file(s) is not False

    def _may(self, kind: str, general: Any, bank: str | None) -> bool:
        if bank not in BANKS or kind not in KINDS:
            return False
        if kind == "rules":
            return True
        # банк выключил модель (пульт) или контур закрыт — посетитель её не включает
        return kind_of(general) != "rules" and not contour.closed(self.settings, bank) and self.ready(kind)

    def provider(self, kind: str | None, general: Any, bank: str | None) -> Any | None:
        """Модель для реплики этого посетителя. None — общая (не выбирал, выбрать нельзя или выбрал её же)."""
        if not kind or not self._may(kind, general, bank) or kind == kind_of(general):
            return None
        if kind == "rules":
            return self.rules
        if kind not in self._built:
            settings = self.settings.model_copy(update={"llm_provider": kind})
            self._built[kind] = make_provider(settings, on_event=self.on_event)
        built = self._built[kind]
        return built if kind_of(built) == kind else None

    def options(self, chosen: str | None, general: Any, bank: str | None) -> list[dict[str, Any]]:
        """Строки выбора для экрана: вид, название, можно ли выбрать и что отвечает сейчас."""
        if bank not in BANKS:
            return []
        now = chosen if chosen and self._may(chosen, general, bank) else kind_of(general)
        if contour.closed(self.settings, bank) and now not in ("rules", "other"):
            now = "rules"
        return [{"id": k, "title": TITLES[k], "ready": self._may(k, general, bank), "active": k == now} for k in KINDS]

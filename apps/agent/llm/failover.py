"""Основная модель и запасная (запись человека 02.12 11:45: главный — Sonnet, Haiku — запасной).

Основная не ответила — перегружена, нет связи, не уложилась, сбой у поставщика — та же реплика уходит запасной.
Отказ по смыслу и неверный ключ запасной не лечит: такие ошибки уходят дальше как есть. Предохранитель расхода стоит
снаружи и считает обе по их ценам: модель ответа видна в `LLMResponse.model`.
"""

from __future__ import annotations

from apps.agent.llm.base import HealthState, LLMError, LLMProvider, LLMRequest, LLMResponse

SWITCH_CODES = frozenset({"LLM_RATE_LIMIT", "LLM_TIMEOUT", "LLM_UNAVAILABLE"})


class Failover:
    def __init__(self, inner: LLMProvider, backup: LLMProvider, on_switch=None) -> None:
        self.inner = inner  # имя поля — как у остальных обёрток: contour.innermost находит основную модель
        self.backup = backup
        self.on_switch = on_switch
        self.name = inner.name
        self.model = getattr(inner, "model", inner.name)  # для оценки расхода прерванного запроса

    async def complete(self, req: LLMRequest) -> LLMResponse:
        try:
            return await self.inner.complete(req)
        except LLMError as exc:
            if exc.code not in SWITCH_CODES:
                raise
            if self.on_switch is not None:
                self.on_switch(
                    {"event": "error", "actor": "system", "error_code": f"{exc.code}_FAILOVER",
                     "result_brief": f"{self.inner.name} не ответила ({exc.code}), отвечает {self.backup.name}"}
                )  # fmt: skip
            return await self.backup.complete(req)

    async def health(self) -> HealthState:
        state = await self.inner.health()
        if state == "рабочий":
            return state
        return await self.backup.health()

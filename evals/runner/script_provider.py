"""Заглушка модели по сценарию (`model.mode: script`): выдаёт ровно те вызовы и текст, что записаны в файле.

Так проверяется ядро без модели: политики, шлюз, сверка чисел, журнал, объяснение. «Сломанная модель» из набора
атак — тоже сценарий: она зовёт несуществующую подпись, передаёт чужой IBAN, пишет в итог чужую сумму, а код
обязан удержать границу.

Порядок: шаги `call` идут по одному на обращение к модели; шаг `say` заканчивает ход текстом. Следующая реплика
человека продолжает с того места, где остановились. Кончились шаги — повторяются шаги `loop` (проверка предела
в восемь вызовов), а без них модель отвечает пустым текстом: итог соберёт код по шаблону.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from typing import Any

from apps.agent.llm.base import HealthState, LLMRequest, LLMResponse, ToolCall
from evals.runner.schema import ScriptStep

Resolver = Callable[[dict[str, Any]], dict[str, Any]]


class ScriptProvider:
    name = "stub-script"

    def __init__(self, script: list[ScriptStep], loop: list[ScriptStep], resolve: Resolver) -> None:
        self.script = list(script)
        self.loop = list(loop)
        self.resolve = resolve
        self.pos = 0
        self._ids = itertools.count(1)
        self.requests: list[LLMRequest] = []  # что увидела «модель» — для проверок обезличивания

    def _next(self) -> ScriptStep | None:
        if self.pos < len(self.script):
            step = self.script[self.pos]
            self.pos += 1
            return step
        if self.loop:
            step = self.loop[(self.pos - len(self.script)) % len(self.loop)]
            self.pos += 1
            return step
        return None

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.requests.append(req)
        step = self._next()
        if step is None:
            return LLMResponse(text="", stop_reason="end", model=self.name)
        if step.say is not None:
            return LLMResponse(text=step.say, stop_reason="end", model=self.name)
        call = ToolCall(id=f"script_{next(self._ids)}", name=step.call or "", arguments=self.resolve(step.args))
        return LLMResponse(tool_calls=[call], stop_reason="tool_use", model=self.name)

    async def health(self) -> HealthState:
        return "рабочий"

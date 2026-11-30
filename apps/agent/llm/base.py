"""Единый интерфейс к модели (docs/05, раздел 6).

«Сообщения + описания операций → текст или вызовы операций».
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Purpose = Literal["understand", "step", "summary"]
StopReason = Literal["end", "tool_use", "max_tokens", "error"]
HealthState = Literal["рабочий", "не рабочий", "ключа нет"]


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMMessage(BaseModel):
    role: Literal["user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    is_error: bool = False
    # Ответ модели как есть (блоки провайдера, включая блоки мышления). Нужен, чтобы вернуть его
    # в историю без правок внутри одного хода; в ключ записи и в журнал не входит.
    raw: list[dict[str, Any]] | None = None


class LLMRequest(BaseModel):
    system: str = ""
    # Изменчивая часть подсказки этого хода (документы разговора, «человек уже ответил»): идёт после `system`,
    # чтобы неизменная `system` читалась из кэша (docs/13, раздел 4, пункт 5)
    system_dynamic: str = ""
    messages: list[LLMMessage]
    tools: list[ToolSpec] = Field(default_factory=list)
    # Сколько первых инструментов одинаковы в каждом ходе (чтение и служебные): до них — точка кэша
    stable_tools: int = 0
    max_tokens: int = 4096
    temperature: float = 0.0
    timeout_s: float = 30.0
    purpose: Purpose = "step"

    @property
    def full_system(self) -> str:
        """Вся подсказка одной строкой — для моделей без кэша по частям (GigaChat, локальная)."""
        return "\n\n".join(part for part in (self.system, self.system_dynamic.strip()) if part)

    def last_user_text(self) -> str:
        for msg in reversed(self.messages):
            if msg.role == "user" and msg.content:
                return msg.content
        return ""

    def tool_messages_since_last_user(self) -> list[LLMMessage]:
        """Ответы операций, пришедшие после последней реплики человека, по порядку."""
        out: list[LLMMessage] = []
        for msg in reversed(self.messages):
            if msg.role == "user":
                break
            if msg.role == "tool":
                out.append(msg)
        out.reverse()
        return out

    def calls_since_last_user(self) -> list[ToolCall]:
        out: list[ToolCall] = []
        for msg in reversed(self.messages):
            if msg.role == "user":
                break
            if msg.role == "assistant":
                out[:0] = msg.tool_calls
        return out

    def cassette_key(self) -> str:
        """Ключ записи для режима воспроизведения.

        Учитываются назначение, обезличенные сообщения и имена инструментов. Идентификаторы вызовов
        заменяются порядковыми номерами, системная подсказка не учитывается: её правка не должна
        обесценивать все записи.
        """
        id_map: dict[str, str] = {}

        def norm_id(value: str | None) -> str | None:
            if value is None:
                return None
            if value not in id_map:
                id_map[value] = f"c{len(id_map) + 1}"
            return id_map[value]

        msgs = []
        for m in self.messages:
            msgs.append(
                {
                    "role": m.role,
                    "content": m.content,
                    "calls": [{"id": norm_id(c.id), "name": c.name, "args": c.arguments} for c in m.tool_calls],
                    "call_id": norm_id(m.tool_call_id),
                    "err": m.is_error,
                }
            )
        payload = {
            "purpose": self.purpose,
            "messages": msgs,
            "tools": sorted(t.name for t in self.tools),
        }
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class LLMUsage(BaseModel):
    input_tokens: int = 0  # без кэша
    output_tokens: int = 0
    cache_write_tokens: int = 0  # записано в кэш (дороже входа в 1,25 раза)
    cache_read_tokens: int = 0  # прочитано из кэша (дешевле входа в 10 раз)
    cost_usd: Decimal = Decimal("0")


class LLMResponse(BaseModel):
    text: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    stop_reason: StopReason = "end"
    model: str
    usage: LLMUsage = Field(default_factory=LLMUsage)
    latency_ms: int = 0
    raw_content: list[dict[str, Any]] | None = None

    def as_message(self) -> LLMMessage:
        """Ответ модели в виде сообщения для продолжения истории в том же ходе."""
        return LLMMessage(role="assistant", content=self.text, tool_calls=self.tool_calls, raw=self.raw_content)


class LLMError(Exception):
    """Сбой модели. `code` — служебный код для журнала и разбора ошибки."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def complete(self, req: LLMRequest) -> LLMResponse: ...

    async def health(self) -> HealthState: ...

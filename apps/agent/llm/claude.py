"""Провайдер Claude по Messages API с вызовом операций.

Ключ передаётся в клиент только явно, из `AGENT_CLAUDE_API_KEY`: клиент без ключа не создаётся вовсе,
чтобы SDK не искал ключи в окружении сам.
Особенности Claude Haiku 5.5, которые здесь учтены:

- `temperature`, `top_p`, `top_k` не отправляются — на этой модели они дают ошибку 400;
- мышление адаптивное (по умолчанию), глубину задаёт `output_config.effort`;
- ответ модели в пределах хода возвращается в историю как есть (`raw`), с блоками мышления: история
  только дописывается, иначе API отклонит запрос;
- отказ по правилам безопасности (`stop_reason == "refusal"`) — ошибка `LLM_REFUSAL`, ответ соберёт код.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import SecretStr

from apps.agent.llm.base import (
    HealthState,
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ToolCall,
)
from apps.agent.llm.budget import cost_usd

STOP_MAP = {"end_turn": "end", "tool_use": "tool_use", "max_tokens": "max_tokens", "stop_sequence": "end"}


def _block_to_dict(block: Any) -> dict[str, Any]:
    if isinstance(block, dict):
        return block
    to_dict = getattr(block, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    return block.model_dump(mode="json", exclude_none=True)


CACHE: dict[str, str] = {"type": "ephemeral"}


def _mark_last_block(messages: list[dict[str, Any]]) -> None:
    """Точка кэша на последнем блоке последнего сообщения (текст реплики или результат операции)."""
    if not messages:
        return
    last = messages[-1]
    content = last.get("content")
    if isinstance(content, str):
        if content:
            last["content"] = [{"type": "text", "text": content, "cache_control": CACHE}]
    elif isinstance(content, list) and content and isinstance(content[-1], dict):
        content[-1] = {**content[-1], "cache_control": CACHE}


def to_api_messages(messages: list[LLMMessage]) -> list[dict[str, Any]]:
    """Сообщения в формат Messages API. Результаты операций подряд — одним сообщением `user`."""
    out: list[dict[str, Any]] = []
    pending_results: list[dict[str, Any]] = []

    def flush() -> None:
        if pending_results:
            out.append({"role": "user", "content": list(pending_results)})
            pending_results.clear()

    for msg in messages:
        if msg.role == "tool":
            block: dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": msg.tool_call_id or "",
                "content": msg.content or "",
            }
            if msg.is_error:
                block["is_error"] = True
            pending_results.append(block)
            continue
        flush()
        if msg.role == "user":
            out.append({"role": "user", "content": msg.content or ""})
        elif msg.raw:
            out.append({"role": "assistant", "content": msg.raw})
        else:
            content: list[dict[str, Any]] = []
            if msg.content:
                content.append({"type": "text", "text": msg.content})
            for call in msg.tool_calls:
                content.append({"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments})
            out.append({"role": "assistant", "content": content or msg.content or ""})
    flush()
    return out


class ClaudeProvider:
    def __init__(
        self,
        api_key: SecretStr,
        model: str = "claude-haiku-5-5",
        effort: str = "low",
        timeout_s: float = 30.0,
        max_retries: int = 1,
        client: Any | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.name = f"claude:{model}"
        self._has_key = bool(api_key.get_secret_value().strip())
        self._client = client
        if self._client is None and self._has_key:
            import anthropic  # ленивый импорт: без SDK работает заглушка

            self._client = anthropic.AsyncAnthropic(
                api_key=api_key.get_secret_value(), timeout=timeout_s, max_retries=max_retries
            )

    def _params(self, req: LLMRequest) -> dict[str, Any]:
        """Запрос к Messages API. Точки кэша (не больше четырёх): после неизменных инструментов, после основной
        подсказки и на последнем блоке разговора — следующий шаг того же хода читает всё до него из кэша."""
        messages = to_api_messages(req.messages)
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": req.max_tokens,
            "messages": messages,
            "output_config": {"effort": self.effort},
        }
        if req.system:
            system: list[dict[str, Any]] = [{"type": "text", "text": req.system, "cache_control": CACHE}]
            if req.system_dynamic.strip():
                system.append({"type": "text", "text": req.system_dynamic.strip()})
            params["system"] = system
        elif req.system_dynamic:
            params["system"] = req.system_dynamic
        if req.tools:
            tools = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in req.tools]
            if 0 < req.stable_tools < len(tools):
                tools[req.stable_tools - 1]["cache_control"] = CACHE
            params["tools"] = tools
        _mark_last_block(messages)
        return params

    async def complete(self, req: LLMRequest) -> LLMResponse:
        if self._client is None:
            raise LLMError("LLM_NO_KEY", "Ключа модели нет")
        started = time.perf_counter()
        try:
            resp = await self._client.with_options(timeout=req.timeout_s).messages.create(**self._params(req))
        except Exception as exc:
            raise self._map_error(exc) from exc
        latency = int((time.perf_counter() - started) * 1000)
        return self.parse_response(resp, latency)

    @staticmethod
    def _map_error(exc: Exception) -> LLMError:
        """Ошибки SDK → служебные коды. Порядок — от частного к общему."""
        if isinstance(exc, LLMError):
            return exc
        try:
            import anthropic
        except ImportError:  # подставной клиент в тестах
            return LLMError("LLM_UNAVAILABLE", "Сбой модели")
        table: list[tuple[type[BaseException], str, str]] = [
            (anthropic.AuthenticationError, "LLM_AUTH", "Ключ модели не принят"),
            (anthropic.PermissionDeniedError, "LLM_AUTH", "Нет доступа к модели"),
            (anthropic.RateLimitError, "LLM_RATE_LIMIT", "Модель перегружена запросами"),
            (anthropic.BadRequestError, "LLM_BAD_REQUEST", "Модель отклонила запрос"),
            (anthropic.APITimeoutError, "LLM_TIMEOUT", "Модель не ответила вовремя"),
            (anthropic.APIConnectionError, "LLM_UNAVAILABLE", "Нет связи с моделью"),
            (anthropic.APIStatusError, "LLM_UNAVAILABLE", "Сбой модели"),
        ]
        for cls, code, text in table:
            if isinstance(exc, cls):
                return LLMError(code, text)
        return LLMError("LLM_UNAVAILABLE", "Сбой модели")

    def parse_response(self, resp: Any, latency_ms: int = 0) -> LLMResponse:
        if resp.stop_reason == "refusal":
            raise LLMError("LLM_REFUSAL", "Модель отказалась отвечать")
        texts: list[str] = []
        calls: list[ToolCall] = []
        for block in resp.content:
            if block.type == "text":
                texts.append(block.text)
            elif block.type == "tool_use":
                args = block.input if isinstance(block.input, dict) else {}
                calls.append(ToolCall(id=block.id, name=block.name, arguments=args))
        usage = LLMUsage(
            input_tokens=int(getattr(resp.usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(resp.usage, "output_tokens", 0) or 0),
            cache_write_tokens=int(getattr(resp.usage, "cache_creation_input_tokens", 0) or 0),
            cache_read_tokens=int(getattr(resp.usage, "cache_read_input_tokens", 0) or 0),
        )
        usage.cost_usd = cost_usd(
            self.model, usage.input_tokens, usage.output_tokens, usage.cache_write_tokens, usage.cache_read_tokens
        )
        stop = STOP_MAP.get(resp.stop_reason or "end_turn", "end")
        if calls:
            stop = "tool_use"
        text = "\n".join(t for t in texts if t.strip()) or None
        return LLMResponse(
            text=text,
            tool_calls=calls,
            stop_reason=stop,  # type: ignore[arg-type]
            model=self.model,
            usage=usage,
            latency_ms=latency_ms,
            raw_content=[_block_to_dict(b) for b in resp.content],
        )

    async def health(self) -> HealthState:
        """Дешёвая проверка ключа подсчётом токенов: без генерации и без вывода значения ключа."""
        if not self._has_key or self._client is None:
            return "ключа нет"
        try:
            await self._client.with_options(timeout=15.0, max_retries=0).messages.count_tokens(
                model=self.model, messages=[{"role": "user", "content": "проверка"}]
            )
        except Exception:  # noqa: BLE001 — любой сбой значит «не рабочий», подробности не нужны
            return "не рабочий"
        return "рабочий"

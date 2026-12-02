"""Провайдер для сервера, совместимого с OpenAI Chat Completions (пункт 3.9).

Так подключается локальная модель — Ollama, LM Studio, vLLM, llama.cpp отдают один и тот же API — и любой
сервис с тем же форматом. Данные клиента при этом не покидают контур банка: адрес сервера задаёт банк.

Настройки:

    AGENT_LLM_PROVIDER=openai_compat
    AGENT_OPENAI_COMPAT_URL=http://127.0.0.1:11434/v1     # адрес сервера, до /chat/completions
    AGENT_OPENAI_COMPAT_MODEL=qwen2.5:14b                 # имя модели на этом сервере
    AGENT_OPENAI_COMPAT_KEY=                              # ключ, если сервер его требует

Провайдер только переводит формат: «сообщения + описания операций → текст или вызовы операций». Всё, что
делает ответ безопасным — шлюз намерения, сверка чисел, границы операций, подпись человеком, — живёт в ядре
и от модели не зависит. Сильная модель или слабая, исполнить платёж она не может: такой операции нет.
"""

from __future__ import annotations

import json
import re
import time
from decimal import Decimal
from typing import Any

import httpx
from pydantic import SecretStr

from apps.agent.llm.base import (
    HealthState,
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    StopReason,
    ToolCall,
    ToolSpec,
)

FINISH_MAP: dict[str, StopReason] = {
    "stop": "end",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "length": "max_tokens",
}


def to_chat_messages(system: str, messages: list[LLMMessage]) -> list[dict[str, Any]]:
    """История в формат Chat Completions: вызовы операций — `tool_calls`, их результаты — роль `tool`."""
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for msg in messages:
        if msg.role == "user":
            out.append({"role": "user", "content": msg.content or ""})
        elif msg.role == "tool":
            out.append({"role": "tool", "tool_call_id": msg.tool_call_id or "", "content": msg.content or ""})
        else:
            item: dict[str, Any] = {"role": "assistant", "content": msg.content or None}
            if msg.tool_calls:
                item["tool_calls"] = [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)},
                    }
                    for call in msg.tool_calls
                ]
            out.append(item)
    return out


def to_chat_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
        for t in tools
    ]


REASON_CHARS = 160  # сколько знаков из отказа сервера уходит в журнал: хватает на «Invalid params: …»
# Рассуждения модели перед ответом (Qwen3, DeepSeek-R1 в Ollama): «<think>…</think>» в тексте — не ответ человеку.
# Незакрытый блок (ответ оборвался на рассуждениях) — текста нет вовсе.
THINK_RE = re.compile(r"<think>.*?(?:</think>|\Z)\s*", re.DOTALL | re.IGNORECASE)


def server_reason(resp: httpx.Response) -> str:
    """Что сервер модели сказал об отказе — поле `message` (или `error.message`, `detail`), иначе начало текста; одной
    строкой и коротко. Без этого в журнале только номер ошибки, а причину не узнать (02.12 22:50: GigaChat на сайте
    отвечал ошибкой, по журналу её было не разобрать)."""
    try:
        data = resp.json()
    except ValueError:
        data = None
    text = ""
    if isinstance(data, dict):
        err = data.get("error")
        for value in (data.get("message"), err.get("message") if isinstance(err, dict) else err, data.get("detail")):
            if isinstance(value, str) and value.strip():
                text = value
                break
    if not text:
        text = resp.text or ""
    return " ".join(text.split())[:REASON_CHARS]


def with_reason(message: str, resp: httpx.Response) -> str:
    reason = server_reason(resp)
    return f"{message}: {reason}" if reason else message


def parse_arguments(raw: Any) -> dict[str, Any]:
    """Аргументы вызова: по стандарту — строка с JSON, у части серверов — уже объект."""
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError as exc:
            raise LLMError("LLM_BAD_RESPONSE", "Модель вернула аргументы операции не в JSON") from exc
        if isinstance(value, dict):
            return value
    raise LLMError("LLM_BAD_RESPONSE", "Модель вернула аргументы операции не объектом")


class OpenAICompatProvider:
    """`LLMProvider` поверх `POST {base_url}/chat/completions`."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: SecretStr | None = None,
        timeout_s: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        name: str | None = None,
        reasoning: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = name or f"openai-compat:{model}"
        self._key = api_key
        self._reasoning = reasoning  # «none» — без рассуждений: Ollama учитывает reasoning_effort, а think — нет
        self._timeout_s = timeout_s
        self._client = httpx.AsyncClient(base_url=self.base_url, transport=transport)

    def _headers(self) -> dict[str, str]:
        key = self._key.get_secret_value().strip() if self._key is not None else ""
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _body(self, req: LLMRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": to_chat_messages(req.full_system, req.messages),
            "max_tokens": req.max_tokens,
            "temperature": req.temperature,
        }
        if req.tools:
            body["tools"] = to_chat_tools(req.tools)
            body["tool_choice"] = "auto"
        if self._reasoning:
            body["reasoning_effort"] = self._reasoning
        return body

    async def _post(self, path: str, body: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        try:
            resp = await self._client.post(path, json=body, headers=self._headers(), timeout=timeout_s)
        except httpx.TimeoutException as exc:
            raise LLMError("LLM_TIMEOUT", "Модель не ответила вовремя") from exc
        except httpx.HTTPError as exc:
            raise LLMError("LLM_UNAVAILABLE", "Нет связи с сервером модели") from exc
        if resp.status_code in (401, 403):
            raise LLMError("LLM_NO_KEY", with_reason("Сервер модели не принял ключ", resp))
        if resp.status_code == 429:
            raise LLMError("LLM_RATE_LIMIT", with_reason("Сервер модели просит подождать", resp))
        if resp.status_code >= 400:
            raise LLMError("LLM_UNAVAILABLE", with_reason(f"Сервер модели ответил ошибкой {resp.status_code}", resp))
        try:
            data = resp.json()
        except ValueError as exc:
            raise LLMError("LLM_BAD_RESPONSE", "Сервер модели ответил не JSON") from exc
        if not isinstance(data, dict):
            raise LLMError("LLM_BAD_RESPONSE", "Сервер модели ответил не по формату")
        return data

    def _parse(self, data: dict[str, Any], started: float) -> LLMResponse:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMError("LLM_BAD_RESPONSE", "В ответе модели нет вариантов")
        message = choices[0].get("message") or {}
        calls: list[ToolCall] = []
        for i, raw in enumerate(message.get("tool_calls") or []):
            fn = (raw or {}).get("function") or {}
            name = str(fn.get("name") or "")
            if not name:
                raise LLMError("LLM_BAD_RESPONSE", "Модель вызвала операцию без имени")
            calls.append(ToolCall(id=str(raw.get("id") or f"call_{i + 1}"), name=name,
                                  arguments=parse_arguments(fn.get("arguments"))))  # fmt: skip
        legacy = message.get("function_call")  # старый формат: один вызов без идентификатора
        if not calls and isinstance(legacy, dict) and legacy.get("name"):
            calls.append(
                ToolCall(id="call_1", name=str(legacy["name"]), arguments=parse_arguments(legacy.get("arguments")))
            )
        text = message.get("content")
        if isinstance(text, str):
            text = THINK_RE.sub("", text)
        usage = data.get("usage") or {}
        finish = str(choices[0].get("finish_reason") or "stop")
        return LLMResponse(
            text=text if isinstance(text, str) and text.strip() else None,
            tool_calls=calls,
            stop_reason="tool_use" if calls else FINISH_MAP.get(finish, "end"),
            model=str(data.get("model") or self.model),
            usage=LLMUsage(
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
                cost_usd=Decimal("0"),  # свой сервер: счёт за токены не выставляется
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    async def complete(self, req: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        data = await self._post("/chat/completions", self._body(req), req.timeout_s or self._timeout_s)
        return self._parse(data, started)

    async def health(self) -> HealthState:
        """Список моделей сервера — запрос без генерации. Ответил — «рабочий»."""
        try:
            resp = await self._client.get("/models", headers=self._headers(), timeout=10.0)
        except httpx.HTTPError:
            return "не рабочий"
        if resp.status_code in (401, 403):
            return "ключа нет"
        return "рабочий" if resp.status_code < 400 else "не рабочий"

    async def aclose(self) -> None:
        await self._client.aclose()

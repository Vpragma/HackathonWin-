"""Адаптер GigaChat API (пункт 3.9). Формат — по официальной документации developers.sber.ru/docs/ru/gigachat:

- токен доступа: `POST https://ngw.devices.sberbank.ru:9443/api/v2/oauth`, заголовки `Authorization: Basic <ключ
  авторизации>` и `RqUID: <uuid4>`, тело `scope=GIGACHAT_API_PERS` (для ИП и юрлиц — `GIGACHAT_API_B2B` или
  `GIGACHAT_API_CORP`); в ответе `access_token` и `expires_at` (миллисекунды), токен живёт 30 минут;
- запросы: `POST https://gigachat.devices.sberbank.ru/api/v1/chat/completions`, `Authorization: Bearer <токен>`,
  нужен `User-Agent`;
- операции описываются в массиве `functions`, режим — `function_call: "auto"`; модель отвечает
  `message.function_call = {"name", "arguments"}` и `functions_state_id`, `finish_reason = "function_call"`;
- в истории ответ модели с вызовом возвращается вместе с `function_call` и `functions_state_id`, результат
  операции — сообщением с ролью `function`, именем операции и JSON в `content`.

Отличия от сервера, совместимого с OpenAI, — только в этом; остальное унаследовано. Вживую адаптер не запускался:
ключа GigaChat у проекта нет (в очереди — отметка «нужен человек»). Формат проверен тестами на ответах,
собранных по документации. Сертификат Минцифры, которого требует сервис, задаётся путём к файлу
(`AGENT_GIGACHAT_CA_BUNDLE`); проверка сертификата не отключается никогда.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import ssl
import time
import uuid
import weakref
from collections.abc import AsyncIterator
from typing import Any

import certifi
import httpx
from pydantic import SecretStr

from apps.agent.llm.base import LLMError, LLMMessage, LLMRequest, LLMResponse
from apps.agent.llm.openai_compat import OpenAICompatProvider, with_reason

# официальный адрес API (02.12 15:20: прежний api.giga.chat отвечал 404 на chat/completions, токен при этом выдавался)
DEFAULT_API_URL = "https://gigachat.devices.sberbank.ru/api/v1"
DEFAULT_AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
DROP_KEYS = frozenset(
    {"$defs", "definitions", "$schema", "title", "default", "examples", "pattern", "format", "maxLength", "minLength",
     "additionalProperties"}  # fmt: skip
)


def plain_schema(schema: Any, defs: dict[str, Any] | None = None) -> Any:
    """Описание параметров операции в виде, который принимает GigaChat (02.12 15:21: 422 «Type properties.amount.type is
    wrong»): у поля один тип — «строка или пусто» становится «строка»; `anyOf`/`oneOf` — первый непустой вариант; ссылки
    `$ref` раскрыты; служебные ключи JSON Schema убраны. Смысл и обязательные поля не меняются."""
    if not isinstance(schema, dict):
        return schema
    defs = schema.get("$defs", defs or {})
    if "$ref" in schema:
        name = str(schema["$ref"]).rsplit("/", 1)[-1]
        merged = {**defs.get(name, {}), **{k: v for k, v in schema.items() if k != "$ref"}}
        return plain_schema(merged, defs)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [o for o in schema[key] if not (isinstance(o, dict) and o.get("type") == "null")]
            rest = {k: v for k, v in schema.items() if k != key}
            return plain_schema({**(options[0] if options else {"type": "string"}), **rest}, defs)
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k in DROP_KEYS:
            continue
        if k == "type" and isinstance(v, list):
            v = next((t for t in v if t != "null"), "string")
        elif k == "properties" and isinstance(v, dict):
            v = {name: plain_schema(p, defs) for name, p in v.items()}
        elif k == "items":
            v = plain_schema(v, defs)
        out[k] = v
    if "enum" in out and "type" not in out:
        out["type"] = "string"
    return out
DEFAULT_MODEL = "GigaChat"
DEFAULT_SCOPE = "GIGACHAT_API_PERS"
USER_AGENT = "hackathonwin-assistant/1.0"
TOKEN_RESERVE_S = 60.0  # токен обновляем за минуту до конца срока
# Ключу физлица GigaChat даёт один одновременный запрос, второй получает 429 (документация, «Описание ошибок», 429).
# Поэтому в одном процессе запросы с таким ключом идут по очереди: два посетителя с «Запасным ИИ» не выбьют друг друга.
ONE_STREAM_SCOPES = frozenset({"GIGACHAT_API_PERS"})
# Дольше очереди не ждём: при наплыве (QR на показе) ход сразу уходит на правила, а не упирается в предел времени хода.
STREAM_WAIT_S = 8.0
_STREAMS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def stream_lock() -> asyncio.Lock:
    """Очередь запросов к GigaChat на этом цикле событий — общая для всех провайдеров процесса (общий и выбранный
    посетителем — разные объекты, а ключ один)."""
    loop = asyncio.get_running_loop()
    lock = _STREAMS.get(loop)
    if lock is None:
        lock = _STREAMS[loop] = asyncio.Lock()
    return lock


@contextlib.asynccontextmanager
async def one_stream() -> AsyncIterator[None]:
    """Черёд на единственный поток ключа физлица; не дождался за `STREAM_WAIT_S` — «модель занята», ход — правилам."""
    lock = stream_lock()
    try:
        await asyncio.wait_for(lock.acquire(), timeout=STREAM_WAIT_S)
    except TimeoutError as exc:
        raise LLMError("LLM_RATE_LIMIT", "GigaChat занят другим запросом: у ключа физлица один поток") from exc
    try:
        yield
    finally:
        lock.release()


def report(err: LLMError) -> None:
    """Отказ GigaChat — одной строкой в журнал сервера: на сайте журнал хода закрыт паролем, а причина нужна сразу.
    В строке только код и ответ сервера (номер ошибки и его слова), без запроса и без ключа."""
    print(f"GigaChat: {err.code} — {err.message}", flush=True)


def to_gigachat_messages(system: str, messages: list[LLMMessage]) -> list[dict[str, Any]]:
    """История в формат GigaChat: вызов — `function_call` (аргументы объектом), результат — роль `function`."""
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    names: dict[str, str] = {}  # идентификатор вызова → имя операции: результат подписывается именем
    for msg in messages:
        if msg.role == "user":
            out.append({"role": "user", "content": msg.content or ""})
        elif msg.role == "tool":
            name = names.get(msg.tool_call_id or "", "")
            content = msg.content or ""
            try:
                json.loads(content)
            except ValueError:
                # результат операции у GigaChat — всегда JSON; текст (например, ошибку) заворачиваем
                content = json.dumps({"error" if msg.is_error else "result": content}, ensure_ascii=False)
            out.append({"role": "function", "name": name, "content": content})
        else:
            item: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                call = msg.tool_calls[0]  # GigaChat вызывает по одной функции за ответ
                names[call.id] = call.name
                item["function_call"] = {"name": call.name, "arguments": call.arguments}
                state = next((b.get("functions_state_id") for b in msg.raw or [] if b.get("functions_state_id")), None)
                if state:
                    item["functions_state_id"] = state
            out.append(item)
    return out


class GigaChatProvider(OpenAICompatProvider):
    """`LLMProvider` для GigaChat: свой вход (OAuth) и свой формат вызова операций."""

    def __init__(
        self,
        auth_key: SecretStr,
        *,
        model: str = DEFAULT_MODEL,
        scope: str = DEFAULT_SCOPE,
        api_url: str = DEFAULT_API_URL,
        auth_url: str = DEFAULT_AUTH_URL,
        ca_bundle: str | None = None,
        timeout_s: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(api_url, model, timeout_s=timeout_s, transport=transport, name=f"gigachat:{model}")
        if ca_bundle and transport is None:
            # сертификат Минцифры — файлом и только для этого клиента; проверка включена всегда
            context = ssl.create_default_context(cafile=certifi.where())
            context.load_verify_locations(cafile=ca_bundle)
            self._client = httpx.AsyncClient(base_url=self.base_url, verify=context)
        self._auth_key = auth_key
        self._scope = scope
        self._auth_url = auth_url
        self._token: str | None = None
        self._token_until = 0.0

    async def _access_token(self) -> str:
        if self._token and time.time() < self._token_until - TOKEN_RESERVE_S:
            return self._token
        key = self._auth_key.get_secret_value().strip()
        if not key:
            raise LLMError("LLM_NO_KEY", "Ключа GigaChat нет")
        headers = {
            "Authorization": f"Basic {key}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        try:
            resp = await self._client.post(self._auth_url, data={"scope": self._scope}, headers=headers, timeout=15.0)
        except httpx.TimeoutException as exc:
            raise LLMError("LLM_TIMEOUT", "Сервис входа GigaChat не ответил вовремя") from exc
        except httpx.HTTPError as exc:
            raise LLMError("LLM_UNAVAILABLE", "Нет связи с сервисом входа GigaChat") from exc
        if resp.status_code in (400, 401, 403):
            raise LLMError("LLM_NO_KEY", with_reason("GigaChat не принял ключ авторизации", resp))
        if resp.status_code >= 400:
            message = f"Сервис входа GigaChat ответил ошибкой {resp.status_code}"
            raise LLMError("LLM_UNAVAILABLE", with_reason(message, resp))
        try:
            data = resp.json()
            token = str(data["access_token"])
            expires_ms = float(data.get("expires_at") or 0)
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMError("LLM_BAD_RESPONSE", "Сервис входа GigaChat ответил не по формату") from exc
        self._token = token
        # expires_at — миллисекунды с 1970 года; нет поля — считаем, что токен живёт 30 минут, как в документации
        self._token_until = expires_ms / 1000 if expires_ms else time.time() + 30 * 60
        return token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token or ''}", "User-Agent": USER_AGENT, "Accept": "application/json"}

    def _body(self, req: LLMRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": to_gigachat_messages(req.full_system, req.messages),
            "max_tokens": req.max_tokens,
            "temperature": req.temperature if req.temperature > 0 else 0.01,  # ноль GigaChat не принимает
        }
        if req.tools:
            body["functions"] = [
                {"name": t.name, "description": t.description, "parameters": plain_schema(t.input_schema)}
                for t in req.tools
            ]
            body["function_call"] = "auto"
        return body

    def _parse(self, data: dict[str, Any], started: float) -> LLMResponse:
        response = super()._parse(data, started)
        if response.tool_calls:
            message = (data.get("choices") or [{}])[0].get("message") or {}
            # у вызова GigaChat нет идентификатора — даём свой; состояние функций вернём в истории как есть
            call = response.tool_calls[0].model_copy(update={"id": f"gc_{uuid.uuid4().hex[:12]}"})
            response.tool_calls = [call]
            state = message.get("functions_state_id")
            if state:
                response.raw_content = [{"functions_state_id": str(state)}]
        return response

    async def complete(self, req: LLMRequest) -> LLMResponse:
        try:
            if self._scope in ONE_STREAM_SCOPES:
                async with one_stream():
                    return await self._complete(req)
            return await self._complete(req)
        except LLMError as err:
            report(err)
            raise

    async def _complete(self, req: LLMRequest) -> LLMResponse:
        await self._access_token()
        try:
            return await super().complete(req)
        except LLMError as err:
            if err.code != "LLM_NO_KEY" or self._token is None:
                raise
        # токен отозван раньше срока: один раз берём новый и повторяем
        self._token = None
        await self._access_token()
        return await super().complete(req)

    async def health(self):  # noqa: ANN201 — HealthState
        if not self._auth_key.get_secret_value().strip():
            return "ключа нет"
        try:
            await self._access_token()
        except LLMError as err:
            return "ключа нет" if err.code == "LLM_NO_KEY" else "не рабочий"
        return await super().health()

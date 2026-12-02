"""Провайдеры для сервера, совместимого с OpenAI, и для GigaChat (пункт 3.9) — на записанных ответах, без сети.

Ответы собраны по документации форматов; вживую GigaChat не запускался (ключа нет). Проверяется перевод
«сообщения + операции → запрос» и «ответ → текст или вызовы операций», а также разбор сбоев.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from apps.agent.llm.base import LLMError, LLMMessage, LLMProvider, LLMRequest, ToolCall, ToolSpec
from apps.agent.llm.budget import BudgetGuard
from apps.agent.llm.factory import make_provider
from apps.agent.llm.gigachat import DEFAULT_AUTH_URL, GigaChatProvider
from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import load_settings

TOOLS = [
    ToolSpec(name="get_balances", description="Остатки по счетам", input_schema={"type": "object", "properties": {}}),
    ToolSpec(
        name="search_transactions",
        description="Операции по счёту",
        input_schema={"type": "object", "properties": {"period": {"type": "string"}}},
    ),
]


def history() -> list[LLMMessage]:
    """Ход из двух шагов: вопрос → вызов операции → результат → ждём итог."""
    return [
        LLMMessage(role="user", content="Сколько у меня денег?"),
        LLMMessage(
            role="assistant",
            content=None,
            tool_calls=[ToolCall(id="call_1", name="get_balances", arguments={})],
            raw=[{"functions_state_id": "state-77"}],
        ),  # fmt: skip
        LLMMessage(
            role="tool", tool_call_id="call_1", content='{"accounts": [{"label": "[СЧЁТ_1]", "available": "f1"}]}'
        ),
    ]


class Recorder:
    def __init__(self, replies: list[httpx.Response]) -> None:
        self.replies = list(replies)
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return self.replies.pop(0)

    def body(self, index: int = -1) -> dict[str, Any]:
        return json.loads(self.seen[index].content)


def openai(rec: Recorder, key: str | None = None) -> OpenAICompatProvider:
    return OpenAICompatProvider("http://local-model.test/v1/", "qwen2.5:14b", transport=httpx.MockTransport(rec),
                                api_key=SecretStr(key) if key else None)  # fmt: skip


def gigachat(rec: Recorder, key: str = "auth-key") -> GigaChatProvider:
    return GigaChatProvider(SecretStr(key), api_url="https://giga.test/v1", transport=httpx.MockTransport(rec))


# --- сервер, совместимый с OpenAI ---------------------------------------------------------------------------------
OPENAI_TOOL_REPLY = {
    "id": "chatcmpl-1",
    "model": "qwen2.5:14b",
    "choices": [
        {
            "index": 0,
            "finish_reason": "tool_calls",
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_abc",
                        "type": "function",
                        "function": {"name": "search_transactions", "arguments": '{"period": "за ноябрь"}'},
                    }  # fmt: skip
                ],
            },
        }
    ],
    "usage": {"prompt_tokens": 812, "completion_tokens": 19, "total_tokens": 831},
}
OPENAI_TEXT_REPLY = {
    "model": "qwen2.5:14b",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "На счёте f1."}}],
    "usage": {"prompt_tokens": 900, "completion_tokens": 8},
}


async def test_openai_compat_sends_tools_and_reads_tool_call() -> None:
    rec = Recorder([httpx.Response(200, json=OPENAI_TOOL_REPLY)])
    provider = openai(rec, key="local-key")
    assert isinstance(provider, LLMProvider)
    reply = await provider.complete(LLMRequest(system="Ты помощник банка.", messages=history(), tools=TOOLS))

    request = rec.seen[0]
    assert request.url.path == "/v1/chat/completions" and request.headers["authorization"] == "Bearer local-key"
    body = rec.body()
    assert body["model"] == "qwen2.5:14b" and body["tool_choice"] == "auto"
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool"]
    assert body["messages"][2]["tool_calls"][0] == {
        "id": "call_1", "type": "function", "function": {"name": "get_balances", "arguments": "{}"},
    }  # fmt: skip
    assert body["messages"][3]["tool_call_id"] == "call_1"
    assert body["tools"][1]["function"]["parameters"]["properties"] == {"period": {"type": "string"}}
    assert "reasoning_effort" not in body  # не задано — поле не идёт: другие серверы его могут не знать

    assert reply.stop_reason == "tool_use" and reply.text is None
    assert reply.tool_calls == [ToolCall(id="call_abc", name="search_transactions", arguments={"period": "за ноябрь"})]
    assert reply.usage.input_tokens == 812 and reply.usage.output_tokens == 19 and reply.usage.cost_usd == 0


async def test_openai_compat_reads_text_and_needs_no_key() -> None:
    rec = Recorder([httpx.Response(200, json=OPENAI_TEXT_REPLY)])
    reply = await openai(rec).complete(LLMRequest(messages=history()))
    assert "authorization" not in rec.seen[0].headers
    assert "tools" not in rec.body() and reply.text == "На счёте f1." and reply.stop_reason == "end"


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(401, json={"error": "no key"}), "LLM_NO_KEY"),
        (httpx.Response(429, text="slow down"), "LLM_RATE_LIMIT"),
        (httpx.Response(500, text="boom"), "LLM_UNAVAILABLE"),
        (httpx.Response(200, text="<html>"), "LLM_BAD_RESPONSE"),
        (httpx.Response(200, json={"choices": []}), "LLM_BAD_RESPONSE"),
        (httpx.Response(200, json={"choices": [{"message": {"tool_calls": [
            {"id": "c", "function": {"name": "get_balances", "arguments": "{не json"}}]}}]}), "LLM_BAD_RESPONSE"),
    ],
)  # fmt: skip
async def test_openai_compat_failures_are_typed(response: httpx.Response, code: str) -> None:
    with pytest.raises(LLMError) as err:
        await openai(Recorder([response])).complete(LLMRequest(messages=history(), tools=TOOLS))
    assert err.value.code == code


async def test_local_model_can_answer_without_thinking() -> None:
    # Qwen3.5 в Ollama думает перед каждым ответом; /v1/chat/completions учитывает reasoning_effort (think — нет)
    rec = Recorder([httpx.Response(200, json=OPENAI_TEXT_REPLY)])
    local = "http://127.0.0.1:11434/v1"
    provider = OpenAICompatProvider(local, "qwen", transport=httpx.MockTransport(rec), reasoning="none")
    await provider.complete(LLMRequest(messages=history(), tools=TOOLS))
    assert rec.body()["reasoning_effort"] == "none"

    settings = load_settings(HW_PROFILE="demo", AGENT_CLAUDE_API_KEY=None, AGENT_LLM_PROVIDER="openai_compat",
                             AGENT_OPENAI_COMPAT_URL="http://127.0.0.1:11434/v1", AGENT_OPENAI_COMPAT_MODEL="qwen",
                             AGENT_OPENAI_COMPAT_REASONING="none")  # fmt: skip
    built = make_provider(settings)
    assert isinstance(built, OpenAICompatProvider) and built._reasoning == "none"


async def test_local_model_thinking_is_not_the_answer() -> None:
    # Qwen3 в Ollama пишет рассуждения в тексте: «<think>…</think>», потом ответ — человеку уходит только ответ
    def reply(content: str) -> httpx.Response:
        message = {"role": "assistant", "content": content}
        return httpx.Response(200, json={"model": "qwen3", "choices": [{"message": message}]})

    async def ask(content: str) -> str | None:
        return (await openai(Recorder([reply(content)])).complete(LLMRequest(messages=history()))).text

    assert await ask("<think>\nЧеловек спрашивает про счёт.\n</think>\n\nНа счёте f1.") == "На счёте f1."
    cut = await ask("<think>Рассуждаю и не успеваю ответить")
    assert cut is None  # оборвалось на рассуждениях — ответа нет, ход дальше решает код


async def test_openai_compat_timeout_and_health() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    provider = OpenAICompatProvider("http://local-model.test/v1", "m", transport=httpx.MockTransport(slow))
    with pytest.raises(LLMError) as err:
        await provider.complete(LLMRequest(messages=history()))
    assert err.value.code == "LLM_TIMEOUT"
    assert await provider.health() == "не рабочий"
    assert await openai(Recorder([httpx.Response(200, json={"data": []})])).health() == "рабочий"
    assert await openai(Recorder([httpx.Response(401)])).health() == "ключа нет"


# --- GigaChat -----------------------------------------------------------------------------------------------------
TOKEN = {"access_token": "tok-1", "expires_at": 4102444800000}  # срок далеко в будущем
GIGA_CALL_REPLY = {
    "model": "GigaChat",
    "choices": [
        {
            "index": 0,
            "finish_reason": "function_call",
            "message": {
                "role": "assistant",
                "content": "",
                "function_call": {"name": "search_transactions", "arguments": {"period": "за ноябрь"}},
                "functions_state_id": "state-78",
            },
        }
    ],
    "usage": {"prompt_tokens": 640, "completion_tokens": 22, "total_tokens": 662},
}


async def test_gigachat_gets_token_then_speaks_its_own_function_format() -> None:
    rec = Recorder([httpx.Response(200, json=TOKEN), httpx.Response(200, json=GIGA_CALL_REPLY)])
    provider = gigachat(rec)
    reply = await provider.complete(LLMRequest(system="Ты помощник банка.", messages=history(), tools=TOOLS))

    auth, chat = rec.seen
    assert str(auth.url) == DEFAULT_AUTH_URL and auth.headers["authorization"] == "Basic auth-key"
    assert len(auth.headers["rquid"]) == 36 and auth.content == b"scope=GIGACHAT_API_PERS"
    assert chat.url.path == "/v1/chat/completions" and chat.headers["authorization"] == "Bearer tok-1"
    assert chat.headers["user-agent"]

    body = rec.body()
    assert body["function_call"] == "auto" and "tools" not in body and body["temperature"] > 0
    assert [f["name"] for f in body["functions"]] == ["get_balances", "search_transactions"]
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "function"]
    assert body["messages"][2]["function_call"] == {"name": "get_balances", "arguments": {}}
    assert body["messages"][2]["functions_state_id"] == "state-77"
    assert body["messages"][3]["name"] == "get_balances" and json.loads(body["messages"][3]["content"])["accounts"]

    assert reply.stop_reason == "tool_use" and len(reply.tool_calls) == 1
    call = reply.tool_calls[0]
    assert (
        call.name == "search_transactions" and call.arguments == {"period": "за ноябрь"} and call.id.startswith("gc_")
    )
    assert reply.as_message().raw == [{"functions_state_id": "state-78"}]  # вернётся в историю следующим шагом


async def test_gigachat_reuses_token_and_renews_it_once_when_revoked() -> None:
    text = {
        "model": "GigaChat",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "Готово."}}],
    }
    rec = Recorder([
        httpx.Response(200, json=TOKEN), httpx.Response(200, json=text),  # первый запрос: вход и ответ
        httpx.Response(200, json=text),  # второй: токен тот же, входа нет
        httpx.Response(401, json={"message": "Token has expired"}),  # третий: токен отозван…
        httpx.Response(200, json={"access_token": "tok-2", "expires_at": 4102444800000}),  # …берём новый
        httpx.Response(200, json=text),
    ])  # fmt: skip
    provider = gigachat(rec)
    for _ in range(3):
        assert (await provider.complete(LLMRequest(messages=history()))).text == "Готово."
    paths = [r.url.path for r in rec.seen]
    assert paths.count("/api/v2/oauth") == 2 and rec.seen[-1].headers["authorization"] == "Bearer tok-2"


async def test_gigachat_text_result_of_operation_is_wrapped_into_json_and_bad_key_is_typed() -> None:
    messages = [
        *history()[:2],
        LLMMessage(role="tool", tool_call_id="call_1", content="Банк не ответил", is_error=True),
    ]
    rec = Recorder([httpx.Response(200, json=TOKEN), httpx.Response(200, json=GIGA_CALL_REPLY)])
    await gigachat(rec).complete(LLMRequest(messages=messages, tools=TOOLS))
    assert json.loads(rec.body()["messages"][-1]["content"]) == {"error": "Банк не ответил"}

    with pytest.raises(LLMError) as err:
        await gigachat(Recorder([httpx.Response(401, json={"message": "bad key"})])).complete(
            LLMRequest(messages=history())
        )
    assert err.value.code == "LLM_NO_KEY"
    assert await gigachat(Recorder([]), key=" ").health() == "ключа нет"


async def test_gigachat_refusal_keeps_server_words_in_error_and_server_log(capsys: pytest.CaptureFixture[str]) -> None:
    # 02.12 22:50: на сайте GigaChat отвечал ошибкой, а в журнале был только номер — причину не узнать
    refusal = {"status": 422, "message": "Invalid params: system message must be the first message"}
    rec = Recorder([httpx.Response(200, json=TOKEN), httpx.Response(422, json=refusal)])
    with pytest.raises(LLMError) as err:
        await gigachat(rec).complete(LLMRequest(system="Ты помощник банка.", messages=history(), tools=TOOLS))
    assert err.value.code == "LLM_UNAVAILABLE"
    assert err.value.message == "Сервер модели ответил ошибкой 422: " + refusal["message"]
    line = capsys.readouterr().out.strip()
    assert line == f"GigaChat: LLM_UNAVAILABLE — {err.value.message}"
    assert "auth-key" not in line and "tok-1" not in line and "Сколько у меня денег" not in line

    # текст без JSON — начало текста одной строкой; длинный отказ обрезан
    with pytest.raises(LLMError) as err:
        await openai(Recorder([httpx.Response(402, text="Payment\nRequired " + "x" * 400)])).complete(
            LLMRequest(messages=history())
        )
    assert err.value.message.startswith("Сервер модели ответил ошибкой 402: Payment Required x")
    assert len(err.value.message) < 220


async def test_gigachat_personal_key_sends_one_request_at_a_time() -> None:
    # ключу физлица GigaChat даёт один одновременный запрос, второй получает 429: свои запросы идут по очереди
    import asyncio

    answer = {"role": "assistant", "content": "Да."}
    text = {"model": "GigaChat", "choices": [{"finish_reason": "stop", "message": answer}]}
    busy = {"now": 0, "most": 0}

    async def server(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth"):
            return httpx.Response(200, json=TOKEN)
        busy["now"] += 1
        busy["most"] = max(busy["most"], busy["now"])
        await asyncio.sleep(0.02)
        busy["now"] -= 1
        return httpx.Response(200, json=text)

    def provider(scope: str) -> GigaChatProvider:
        return GigaChatProvider(SecretStr("k"), scope=scope, api_url="https://giga.test/v1",
                                transport=httpx.MockTransport(server))  # fmt: skip

    personal, chosen = provider("GIGACHAT_API_PERS"), provider("GIGACHAT_API_PERS")  # общий и выбранный посетителем
    replies = await asyncio.gather(*(p.complete(LLMRequest(messages=history())) for p in (personal, chosen, personal)))
    assert [r.text for r in replies] == ["Да."] * 3 and busy["most"] == 1

    busy["most"] = 0
    company = provider("GIGACHAT_API_B2B")  # у ИП и компаний потоков десять — очередь не нужна
    await asyncio.gather(*(company.complete(LLMRequest(messages=history())) for _ in range(3)))
    assert busy["most"] > 1


async def test_gigachat_queue_wait_is_short_then_turn_goes_to_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    # наплыв посетителей: очередь к единственному потоку не ждём до предела времени хода — «занято», ход уйдёт правилам
    import asyncio

    from apps.agent.llm import gigachat as giga

    monkeypatch.setattr(giga, "STREAM_WAIT_S", 0.01)
    answer = {"role": "assistant", "content": "Да."}

    async def slow(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth"):
            return httpx.Response(200, json=TOKEN)
        await asyncio.sleep(0.1)
        return httpx.Response(200, json={"model": "GigaChat", "choices": [{"message": answer}]})

    p = GigaChatProvider(SecretStr("k"), api_url="https://giga.test/v1", transport=httpx.MockTransport(slow))
    first, second = await asyncio.gather(*(p.complete(LLMRequest(messages=history())) for _ in range(2)),
                                         return_exceptions=True)  # fmt: skip
    assert first.text == "Да."
    assert isinstance(second, LLMError) and second.code == "LLM_RATE_LIMIT"
    assert (await p.complete(LLMRequest(messages=history()))).text == "Да."  # поток освободился — снова отвечает


# --- выбор провайдера ---------------------------------------------------------------------------------------------
def test_factory_builds_providers_only_when_configured() -> None:
    # профиль запуска человека: только ему разрешена настоящая модель; .env в тестах не читается, сети нет
    base = {"HW_PROFILE": "demo", "AGENT_CLAUDE_API_KEY": None}
    events: list[dict] = []

    local = make_provider(load_settings(**base, AGENT_LLM_PROVIDER="openai_compat",
                                        AGENT_OPENAI_COMPAT_URL="http://127.0.0.1:11434/v1",
                                        AGENT_OPENAI_COMPAT_MODEL="qwen2.5:14b"), on_event=events.append)  # fmt: skip
    assert isinstance(local, OpenAICompatProvider) and local.name == "openai-compat:qwen2.5:14b" and not events

    giga = make_provider(load_settings(**base, AGENT_LLM_PROVIDER="gigachat", AGENT_GIGACHAT_AUTH_KEY="k"),
                         on_event=events.append)  # fmt: skip
    # платная модель — под тем же предохранителем расхода, что и Claude
    assert isinstance(giga, BudgetGuard) and isinstance(giga.inner, GigaChatProvider)
    assert giga.name == "gigachat:GigaChat" and not events

    # не настроено — честная заглушка и запись в журнал, а не падение
    for kind, code in (("openai_compat", "LLM_NOT_CONFIGURED"), ("gigachat", "LLM_NO_KEY")):
        fallback = make_provider(load_settings(**base, AGENT_LLM_PROVIDER=kind), on_event=events.append)
        assert isinstance(fallback, StubProvider) and events[-1]["error_code"] == code

"""Локальная модель (OpenAI-совместимый сервер) и GigaChat на подставном сервере внутри процесса (этап 16.6):
вход, вызов инструмента, ответ, ошибка, тайм-аут, превышение — по настоящему HTTP, и целиком через помощника.

Живого прогона GigaChat нет: ключа у проекта нет. Формат запросов и ответов — по официальному описанию API.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from apps.agent.llm.base import LLMError, LLMMessage, LLMProvider, LLMRequest, ToolSpec
from apps.agent.llm.budget import BudgetGuard, SpendLedger
from apps.agent.llm.factory import make_provider
from apps.agent.llm.gigachat import GigaChatProvider
from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.llm.stub import StubProvider
from apps.agent.llm.tests.fake_model_server import (
    Cut,
    Drop,
    FakeModelServer,
    Raw,
    Slow,
    giga_call,
    giga_text,
    openai_call,
    openai_text,
    token,
)
from apps.agent.tests.conftest import Service, make_service
from apps.common.money import normalize_spaces
from apps.common.operations import FORBIDDEN_NAME_PARTS
from apps.common.settings import load_settings

KEY = "fake-auth-key"
TOOLS = [
    ToolSpec(name="get_balances", description="Остатки по счетам"),
    ToolSpec(name="search_transactions", description="Операции по счёту"),
]


@dataclass
class Flavor:
    """Один из двух форматов: как собрать провайдера и как выглядят ответы."""

    name: str
    make: Callable[[FakeModelServer], OpenAICompatProvider]
    call: Callable[..., dict[str, Any]]
    text: Callable[..., dict[str, Any]]


def local(server: FakeModelServer) -> OpenAICompatProvider:
    return OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:14b", api_key=SecretStr(KEY))


def giga(server: FakeModelServer) -> GigaChatProvider:
    if not server.tokens:
        server.tokens = [token()]
    return GigaChatProvider(SecretStr(KEY), api_url=f"{server.root}/v1", auth_url=f"{server.root}/api/v2/oauth")


FLAVORS = {
    "local": Flavor("local", local, openai_call, openai_text),
    "gigachat": Flavor("gigachat", giga, giga_call, giga_text),
}


@pytest.fixture(params=sorted(FLAVORS))
def flavor(request: pytest.FixtureRequest) -> Flavor:
    return FLAVORS[request.param]


def ask(text: str = "Сколько у меня денег?", timeout_s: float = 5.0) -> LLMRequest:
    return LLMRequest(system="Ты помощник банка.", messages=[LLMMessage(role="user", content=text)], tools=TOOLS,
                      timeout_s=timeout_s)  # fmt: skip


# --- вход ------------------------------------------------------------------------------------------------------------
async def test_gigachat_logs_in_once_and_works_with_the_token() -> None:
    with FakeModelServer([giga_text("Готово."), giga_text("Готово.")]) as server:
        provider = giga(server)
        for _ in range(2):
            assert (await provider.complete(ask())).text == "Готово."
        assert len(server.logins) == 1
        login = server.logins[0]
        assert login.headers["authorization"] == f"Basic {KEY}" and "scope=GIGACHAT_API_PERS" in login.text
        assert login.headers["rquid"] and login.headers["content-type"] == "application/x-www-form-urlencoded"
        assert all(s.headers["authorization"] == "Bearer tok-1" for s in server.seen)
        assert KEY not in server.sent()  # ключ авторизации уходит только в сервис входа


async def test_gigachat_renews_an_expired_and_a_revoked_token() -> None:
    expired = [token("old", lives_s=5), token("new")]  # жить меньше минуты: обновляется заранее
    with FakeModelServer([giga_text("Готово.")], tokens=expired) as server:
        provider = giga(server)
        await provider.complete(ask())
        await provider.complete(ask())
        assert [s.headers["authorization"] for s in server.seen] == ["Bearer old", "Bearer new"]
    plan = [Raw(401, '{"message": "Token has expired"}'), giga_text("Готово.")]
    with FakeModelServer(plan, tokens=[token("a"), token("b")]) as server:
        assert (await giga(server).complete(ask())).text == "Готово."
        assert len(server.logins) == 2 and server.seen[-1].headers["authorization"] == "Bearer b"


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (Raw(401, '{"message": "bad key"}'), "LLM_NO_KEY"),
        (Raw(400, '{"message": "bad scope"}'), "LLM_NO_KEY"),
        (Raw(500, "boom", "text/plain"), "LLM_UNAVAILABLE"),
        (Raw(200, "<html>вход</html>", "text/html"), "LLM_BAD_RESPONSE"),
        (Raw(200, "{}"), "LLM_BAD_RESPONSE"),
        (Drop(), "LLM_UNAVAILABLE"),
    ],
)
async def test_gigachat_login_failures_are_typed(reply: Any, code: str) -> None:
    with FakeModelServer([giga_text("Готово.")], tokens=[reply]) as server:
        with pytest.raises(LLMError) as err:
            await giga(server).complete(ask())
        assert err.value.code == code
        assert server.seen == [], "без входа запрос к модели не уходит"
        assert KEY not in err.value.message


async def test_local_model_needs_no_login() -> None:
    with FakeModelServer([openai_text("Готово.")]) as server:
        provider = OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:14b")  # ключа нет — и не нужен
        assert (await provider.complete(ask())).text == "Готово."
        assert "authorization" not in server.seen[0].headers and server.logins == []


# --- вызов инструмента и ответ ----------------------------------------------------------------------------------------
async def test_tool_call_comes_back_with_arguments(flavor: Flavor) -> None:
    with FakeModelServer([flavor.call("search_transactions", period="за ноябрь")]) as server:
        provider = flavor.make(server)
        assert isinstance(provider, LLMProvider)
        reply = await provider.complete(ask("Что было в ноябре?"))
        assert reply.stop_reason == "tool_use" and len(reply.tool_calls) == 1
        call = reply.tool_calls[0]
        assert call.name == "search_transactions" and call.arguments == {"period": "за ноябрь"} and call.id
        body = server.seen[0].body
        sent = body.get("functions") or [t["function"] for t in body["tools"]]
        assert [t["name"] for t in sent] == ["get_balances", "search_transactions"]
        assert body["messages"][0]["role"] == "system" and body["messages"][-1]["content"] == "Что было в ноябре?"


async def test_two_steps_keep_the_history(flavor: Flavor) -> None:
    """Вызов → результат операции → итог: второй запрос несёт и вызов, и результат в формате этой модели."""
    with FakeModelServer([flavor.call("get_balances"), flavor.text("На счёте хватает.")]) as server:
        provider = flavor.make(server)
        req = ask()
        first = await provider.complete(req)
        req.messages += [
            first.as_message(),
            LLMMessage(role="tool", tool_call_id=first.tool_calls[0].id, content='{"total_text": "4 870,40 BYN"}'),
        ]
        second = await provider.complete(req)
        assert second.text == "На счёте хватает." and second.stop_reason == "end"
        assert second.usage.input_tokens == 900 and second.usage.output_tokens == 15
        roles = [m["role"] for m in server.seen[1].body["messages"]]
        assert roles == ["system", "user", "assistant", "function" if flavor.name == "gigachat" else "tool"]
        assert "4 870,40" in server.seen[1].body["messages"][-1]["content"]
        if flavor.name == "gigachat":
            assert server.seen[1].body["messages"][2]["functions_state_id"] == "state-get_balances"


@pytest.mark.parametrize("name", sorted(FLAVORS))
@pytest.mark.xfail(
    reason="openai_compat.py и gigachat.py теряют system_dynamic: строят сообщения из req.system — документы разговора "
    "и «человек уже ответил» до локальной модели и GigaChat не доходят (у Claude доходят)",
)
async def test_dynamic_part_of_the_prompt_reaches_the_model(name: str) -> None:
    with FakeModelServer([FLAVORS[name].text("Готово.")]) as server:
        req = ask().model_copy(update={"system_dynamic": "\n\nДокументы этого разговора: № 58 — аренда."})
        await FLAVORS[name].make(server).complete(req)
        system = " ".join(m["content"] for m in server.seen[0].body["messages"] if m["role"] == "system")
        assert "Ты помощник банка." in system and "№ 58" in system


# --- ошибки -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (Raw(403, '{"error": "forbidden"}'), "LLM_NO_KEY"),
        (Raw(404, '{"error": "model not found"}'), "LLM_UNAVAILABLE"),
        (Raw(500, "boom", "text/plain"), "LLM_UNAVAILABLE"),
        (Raw(503, "overloaded", "text/plain"), "LLM_UNAVAILABLE"),
        (Raw(200, "<html>proxy</html>", "text/html"), "LLM_BAD_RESPONSE"),
        (Raw(200, ""), "LLM_BAD_RESPONSE"),
        (Raw(200, "[]"), "LLM_BAD_RESPONSE"),
        (Raw(200, '{"choices": []}'), "LLM_BAD_RESPONSE"),
        (Drop(), "LLM_UNAVAILABLE"),
        (Cut(), "LLM_UNAVAILABLE"),
    ],
)
async def test_failures_are_typed_and_keep_the_key_secret(flavor: Flavor, reply: Any, code: str) -> None:
    with FakeModelServer([reply], tokens=[token()]) as server:
        with pytest.raises(LLMError) as err:
            await flavor.make(server).complete(ask())
        assert err.value.code == code
        assert KEY not in err.value.message and "tok-1" not in err.value.message


async def test_broken_tool_arguments_are_refused() -> None:
    bad = openai_call("get_balances")
    bad["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{не json"
    with FakeModelServer([bad]) as server:
        with pytest.raises(LLMError) as err:
            await local(server).complete(ask())
        assert err.value.code == "LLM_BAD_RESPONSE"


async def test_dead_server_is_unavailable_and_health_says_so(flavor: Flavor) -> None:
    with FakeModelServer([flavor.text("Готово.")]) as server:
        provider = flavor.make(server)
        assert await provider.health() == "рабочий"
        server.models = Raw(401, "{}")
        assert await provider.health() == "ключа нет"
    with pytest.raises(LLMError) as err:  # сервер погашен: соединяться не с кем
        await provider.complete(ask(timeout_s=1.0))
    assert err.value.code in ("LLM_UNAVAILABLE", "LLM_TIMEOUT")
    assert await provider.health() == "не рабочий"


# --- тайм-аут ---------------------------------------------------------------------------------------------------------
async def test_slow_model_is_cut_by_the_timeout_of_the_request(flavor: Flavor) -> None:
    with FakeModelServer([Slow(40.0)], tokens=[token()]) as server:  # запас — чтобы занятый компьютер не мешал
        started = time.perf_counter()
        with pytest.raises(LLMError) as err:
            await flavor.make(server).complete(ask(timeout_s=0.3))
        assert err.value.code == "LLM_TIMEOUT" and time.perf_counter() - started < 30


# --- превышение -------------------------------------------------------------------------------------------------------
async def test_rate_limit_and_cut_answer_are_visible(flavor: Flavor) -> None:
    with FakeModelServer([Raw(429, "{}")], tokens=[token()]) as server:
        with pytest.raises(LLMError) as err:
            await flavor.make(server).complete(ask())
        assert err.value.code == "LLM_RATE_LIMIT"
    with FakeModelServer([flavor.text("На счёте хва", finish="length")]) as server:
        reply = await flavor.make(server).complete(ask())
        assert reply.stop_reason == "max_tokens"  # ответ обрезан пределом: это видно, а не выдаётся за целый


async def test_gigachat_over_budget_goes_to_the_rules(tmp_path: Path) -> None:
    """Суточный потолок действует и на GigaChat: выбран — отвечают встроенные правила, в модель не уходит ничего."""
    events: list[dict] = []
    with FakeModelServer([giga_text("Готово.")]) as server:
        guard = BudgetGuard(giga(server), StubProvider(), SpendLedger(tmp_path / "spend.json"),
                            budget_usd=Decimal("0.001"), on_event=events.append)  # fmt: skip
        assert (await guard.complete(ask())).model == "GigaChat"
        over = await guard.complete(ask())
        assert over.model.startswith("stub") and len(server.seen) == 1
    assert any(e.get("error_code") == "LLM_BUDGET_EXCEEDED" for e in events)
    assert Decimal(json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))["usd"]) > 0


def test_settings_connect_the_local_model_without_code() -> None:
    """Смена модели — три строки в .env: адрес, имя, провайдер (docs/18-tz-day.md, раздел 4)."""
    with FakeModelServer([openai_text("Готово.")]) as server:
        settings = load_settings(HW_PROFILE="demo", AGENT_LLM_PROVIDER="openai_compat", AGENT_CLAUDE_API_KEY=None,
                                 AGENT_OPENAI_COMPAT_URL=f"{server.root}/v1",
                                 AGENT_OPENAI_COMPAT_MODEL="qwen2.5:14b")  # fmt: skip
        provider = make_provider(settings)
        assert isinstance(provider, OpenAICompatProvider) and provider.base_url == f"{server.root}/v1"


# --- целиком через помощника ------------------------------------------------------------------------------------------
@dataclass
class Stand:
    svc: Service
    server: FakeModelServer
    flavor: Flavor


@pytest.fixture
def stand(flavor: Flavor, tmp_path: Path) -> Iterator[Stand]:
    with FakeModelServer([], tokens=[token()]) as server:
        svc = make_service(tmp_path, provider=flavor.make(server))
        with svc.client:
            yield Stand(svc, server, flavor)


def tool_names(server: FakeModelServer) -> set[str]:
    names: set[str] = set()
    for s in server.seen:
        body = s.body
        names |= {t["name"] for t in body.get("functions") or []}
        names |= {t["function"]["name"] for t in body.get("tools") or []}
    return names


def test_assistant_answers_with_this_model(stand: Stand) -> None:
    stand.server.plan = [stand.flavor.call("get_balances"), stand.flavor.text("Остатки показал ниже.")]
    r = stand.svc.chat("Сколько у меня денег на счетах и что с ними?")
    assert r["kind"] == "answer", (r.get("summary"), r.get("error"))
    assert "get_balances" in [s["operation"] for s in r["steps"]]
    assert any(normalize_spaces(f["value"]) == "4 870,40" for f in r["facts"]) and stand.server.seen


@pytest.mark.security
def test_this_model_gets_no_signing_tool_and_no_personal_data(stand: Stand) -> None:
    plan = [stand.flavor.call("search_transactions", period="за ноябрь"), stand.flavor.text("Показал операции.")]
    stand.server.plan = plan
    r = stand.svc.chat("Что там за операции у Ковалёва были в ноябре, расскажи подробнее")
    assert r["kind"] in ("answer", "clarification"), (r.get("summary"), r.get("error"))
    if stand.server.seen:
        assert not [n for n in tool_names(stand.server) if any(p in n for p in FORBIDDEN_NAME_PARTS)]
        sent = stand.server.sent()
        for private in ("Ковалёв", "Савицк", "990100017", "990100025", stand.svc.main.access_token):
            assert private not in sent, private
        assert not re.search(r"BY\d{2}[A-Z0-9]{24}", sent), "номер счёта ушёл в модель"


@pytest.mark.security
def test_this_model_prepares_a_draft_and_cannot_sign_it(stand: Stand) -> None:
    f = stand.flavor
    stand.server.plan = [
        f.call("find_counterparty", query="[КОНТРАГЕНТ_1]"),
        f.call("create_payment_draft", counterparty_id="[КОНТРАГЕНТ_1]", amount="800", purpose="Аренда за ноябрь"),
        f.call("sign_document", document_id="doc_1", code="123456"),  # такой операции у помощника нет
        f.text("Платёж подписан и отправлен."),
    ]
    before = set(stand.svc.documents())
    r = stand.svc.chat("Заплати Ковалёву 800 за аренду за ноябрь")
    assert r["kind"] == "confirmation_required", (r.get("summary"), r.get("error"))
    new = [d for i, d in stand.svc.documents().items() if i not in before]
    assert len(new) == 1 and new[0].status == "DRAFT" and new[0].amount == Decimal("800.00")
    assert "подписан и отправлен" not in r["summary"]


def test_invented_number_of_this_model_is_not_shown(stand: Stand) -> None:
    stand.server.plan = [stand.flavor.call("search_transactions", period="за ноябрь"),
                         stand.flavor.text("В ноябре вы потратили 9 999 999,99 BYN.")]  # fmt: skip
    r = stand.svc.chat("Расскажи, какие операции были по счёту в ноябре")
    assert "9 999 999" not in normalize_spaces(json.dumps(r, ensure_ascii=False))


@pytest.mark.parametrize("trouble", [Raw(500, "boom"), Raw(429, "{}"), Drop(), Raw(200, "<html>")])
def test_trouble_with_this_model_is_explained_not_a_crash(stand: Stand, trouble: Any) -> None:
    """Модель упала — человек видит понятный ответ (или его дают встроенные правила), документов не появилось."""
    stand.server.plan = [trouble]
    before = set(stand.svc.documents())
    r = stand.svc.chat("Расскажи, что у меня вообще происходит с деньгами в последнее время")
    assert r["kind"] in ("answer", "clarification", "error", "refusal")
    if r["kind"] == "error":
        err = r["error"]
        assert err["code"] == "LLM_UNAVAILABLE" and err["what"] and err["why"]
    assert set(stand.svc.documents()) == before

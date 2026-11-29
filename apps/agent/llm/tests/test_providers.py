import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from apps.agent.llm.base import LLMError, LLMMessage, LLMRequest, LLMResponse, LLMUsage, ToolCall, ToolSpec
from apps.agent.llm.budget import BudgetGuard, SpendLedger, cost_usd
from apps.agent.llm.cassette import CassetteStore, RecordingProvider, ReplayProvider
from apps.agent.llm.claude import ClaudeProvider, to_api_messages
from apps.agent.llm.factory import make_provider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import load_settings


def simple_request(text: str = "Сколько у меня денег?") -> LLMRequest:
    return LLMRequest(
        messages=[LLMMessage(role="user", content=text)],
        tools=[ToolSpec(name="get_balances", description="Остатки")],
    )


# --- кассеты -----------------------------------------------------------------------------------------------


def test_cassette_key_ignores_call_ids_and_system():
    def build(call_id: str, system: str) -> LLMRequest:
        return LLMRequest(
            system=system,
            messages=[
                LLMMessage(role="user", content="x"),
                LLMMessage(role="assistant", tool_calls=[ToolCall(id=call_id, name="get_balances")]),
                LLMMessage(role="tool", tool_call_id=call_id, content="{}"),
            ],
            tools=[ToolSpec(name="get_balances", description="")],
        )

    assert build("a1", "s1").cassette_key() == build("zz", "s2").cassette_key()
    other = build("a1", "s1")
    other.messages[0].content = "y"
    assert other.cassette_key() != build("a1", "s1").cassette_key()


async def test_record_then_replay_without_network(tmp_path):
    store = CassetteStore(tmp_path)
    recorder = RecordingProvider(StubProvider(), store, "demo")
    recorded = await recorder.complete(simple_request())
    assert (tmp_path / "demo.jsonl").exists()

    fresh = CassetteStore(tmp_path)
    replay = ReplayProvider(fresh)
    replayed = await replay.complete(simple_request())
    assert [c.name for c in replayed.tool_calls] == [c.name for c in recorded.tool_calls]
    assert replayed.model == "stub-replay"
    assert len(fresh) == 1


async def test_replay_miss_is_loud_in_strict_mode(tmp_path):
    replay = ReplayProvider(CassetteStore(tmp_path))
    with pytest.raises(LLMError) as err:
        await replay.complete(simple_request())
    assert err.value.code == "REPLAY_MISS"


async def test_replay_miss_falls_back_to_rules_in_demo(tmp_path):
    replay = ReplayProvider(CassetteStore(tmp_path), fallback=StubProvider())
    resp = await replay.complete(simple_request())
    assert [c.name for c in resp.tool_calls] == ["get_balances"]


# --- бюджет ------------------------------------------------------------------------------------------------


def test_cost_table():
    assert cost_usd("claude-haiku-5-5", 100_000, 100_000) == Decimal("0.06")
    assert cost_usd("claude-sonnet-5-5", 1_000_000, 0) == Decimal("2")
    assert cost_usd("stub-rules", 10**9, 10**9) == Decimal("0")
    # длинный запрос у Haiku 5.5 — по второй цене
    assert cost_usd("claude-haiku-5-5", 200_000, 0) == Decimal("0.1")
    # неизвестная модель — по самой дорогой цене
    assert cost_usd("other-model", 1_000_000, 0) == Decimal("2")


def test_ledger_resets_each_day(tmp_path):
    day = {"d": date(2026, 11, 28)}
    ledger = SpendLedger(tmp_path / "spend.json", today=lambda: day["d"])
    ledger.add(LLMUsage(input_tokens=10, output_tokens=5, cost_usd=Decimal("1.25")))
    ledger.add(LLMUsage(input_tokens=10, output_tokens=5, cost_usd=Decimal("0.75")))
    assert ledger.spent() == Decimal("2.00")
    assert ledger.snapshot()["calls"] == 2
    day["d"] = date(2026, 11, 29)
    assert ledger.spent() == Decimal("0")


class PaidProvider:
    name = "claude:claude-haiku-5-5"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            text="ok",
            model="claude-haiku-5-5",
            usage=LLMUsage(input_tokens=100_000, output_tokens=100_000),
        )

    async def health(self):
        return "рабочий"


async def test_budget_guard_switches_to_stub_and_logs(tmp_path):
    events: list[dict] = []
    paid = PaidProvider()
    guard = BudgetGuard(
        paid,
        StubProvider(),
        SpendLedger(tmp_path / "spend.json"),
        budget_usd=Decimal("0.10"),
        on_event=events.append,
    )
    first = await guard.complete(simple_request())
    assert first.usage.cost_usd == Decimal("0.06")  # посчитано по таблице цен
    second = await guard.complete(simple_request())
    assert paid.calls == 2
    assert second.model == "claude-haiku-5-5"
    assert any(e["error_code"] == "LLM_BUDGET_EXCEEDED" for e in events)
    third = await guard.complete(simple_request())
    assert paid.calls == 2  # дальше модель не зовётся
    assert third.model == "stub-rules"


# --- Claude ------------------------------------------------------------------------------------------------


def test_to_api_messages_groups_tool_results_and_keeps_raw():
    raw = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "t1", "name": "a"},
    ]
    msgs = to_api_messages(
        [
            LLMMessage(role="user", content="привет"),
            LLMMessage(
                role="assistant",
                tool_calls=[ToolCall(id="t1", name="a"), ToolCall(id="t2", name="b")],
                raw=raw,
            ),
            LLMMessage(role="tool", tool_call_id="t1", content="{}"),
            LLMMessage(role="tool", tool_call_id="t2", content="ошибка", is_error=True),
        ]
    )
    assert msgs[0] == {"role": "user", "content": "привет"}
    assert msgs[1] == {"role": "assistant", "content": raw}
    assert msgs[2]["role"] == "user"
    assert [b["tool_use_id"] for b in msgs[2]["content"]] == ["t1", "t2"]
    assert msgs[2]["content"][1]["is_error"] is True
    assert len(msgs) == 3


def test_to_api_messages_without_raw_builds_tool_use_blocks():
    msgs = to_api_messages(
        [
            LLMMessage(role="user", content="x"),
            LLMMessage(
                role="assistant",
                content="думаю",
                tool_calls=[ToolCall(id="t1", name="a", arguments={"q": 1})],
            ),
        ]
    )
    assert msgs[1]["content"] == [
        {"type": "text", "text": "думаю"},
        {"type": "tool_use", "id": "t1", "name": "a", "input": {"q": 1}},
    ]


class Block(SimpleNamespace):
    def to_dict(self):
        return {k: v for k, v in vars(self).items()}


class FakeMessages:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.params: dict | None = None

    async def create(self, **params):
        self.params = params
        if self.error:
            raise self.error
        return self.response

    async def count_tokens(self, **params):
        if self.error:
            raise self.error
        return SimpleNamespace(input_tokens=3)


class FakeClient:
    def __init__(self, messages: FakeMessages) -> None:
        self.messages = messages

    def with_options(self, **_):
        return self


def fake_response(stop_reason="tool_use"):
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[
            Block(type="thinking", thinking="", signature="sig"),
            Block(type="text", text="Смотрю остатки"),
            Block(type="tool_use", id="toolu_1", name="get_balances", input={}),
        ],
        usage=SimpleNamespace(input_tokens=1200, output_tokens=80),
    )


async def test_claude_provider_request_shape_and_parsing():
    fake = FakeMessages(fake_response())
    provider = ClaudeProvider(SecretStr("sk-test"), client=FakeClient(fake))
    resp = await provider.complete(LLMRequest(system="sys", messages=[LLMMessage(role="user", content="hi")]))
    assert fake.params is not None
    assert fake.params["model"] == "claude-haiku-5-5"
    assert fake.params["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    assert fake.params["output_config"] == {"effort": "low"}
    # Haiku 5.5 отклоняет параметры выборки — их нет в запросе
    for forbidden in ("temperature", "top_p", "top_k", "tool_choice"):
        assert forbidden not in fake.params
    assert resp.stop_reason == "tool_use"
    assert resp.tool_calls[0].name == "get_balances"
    assert resp.text == "Смотрю остатки"
    assert resp.usage.input_tokens == 1200
    assert resp.usage.cost_usd == cost_usd("claude-haiku-5-5", 1200, 80)
    assert resp.raw_content is not None and resp.raw_content[0]["type"] == "thinking"
    assert resp.as_message().raw == resp.raw_content


async def test_claude_refusal_is_an_error():
    provider = ClaudeProvider(SecretStr("sk-test"), client=FakeClient(FakeMessages(fake_response("refusal"))))
    with pytest.raises(LLMError) as err:
        await provider.complete(simple_request())
    assert err.value.code == "LLM_REFUSAL"


async def test_claude_errors_become_llm_errors():
    provider = ClaudeProvider(SecretStr("sk-test"), client=FakeClient(FakeMessages(error=RuntimeError("boom"))))
    with pytest.raises(LLMError):
        await provider.complete(simple_request())
    assert await provider.health() == "не рабочий"


async def test_claude_health_states():
    assert await ClaudeProvider(SecretStr("")).health() == "ключа нет"
    ok = ClaudeProvider(SecretStr("sk-test"), client=FakeClient(FakeMessages(fake_response())))
    assert await ok.health() == "рабочий"


# --- выбор провайдера --------------------------------------------------------------------------------------


def test_factory_without_key_gives_rules_stub():
    provider = make_provider(load_settings(AGENT_LLM_PROVIDER="auto"))
    assert provider.name == "stub-rules"


def test_factory_replay_mode(tmp_path):
    settings = load_settings(AGENT_STUB_MODE="replay")
    assert make_provider(settings, cassette_dir=tmp_path).name == "stub-replay"


def test_factory_with_key_wraps_claude_in_budget_guard(tmp_path):
    settings = load_settings(
        AGENT_LLM_PROVIDER="auto", AGENT_CLAUDE_API_KEY="sk-test-not-real", HW_DATA_DIR=str(tmp_path), HW_PROFILE="demo"
    )
    provider = make_provider(settings)
    assert isinstance(provider, BudgetGuard)
    assert provider.name == "claude:claude-haiku-5-5"
    assert isinstance(provider.inner, ClaudeProvider)
    assert provider.inner.effort == "low"
    assert provider.ledger.path == tmp_path / "agent" / "llm_spend.json"


def test_factory_refuses_models_outside_allowlist():
    events: list[dict] = []
    settings = load_settings(
        AGENT_LLM_PROVIDER="claude",
        AGENT_CLAUDE_API_KEY="sk-test-not-real",
        AGENT_LLM_MODEL="claude-opus-5-5",
        HW_PROFILE="demo",
    )
    assert make_provider(settings, on_event=events.append).name == "stub-rules"
    assert events[0]["error_code"] == "LLM_MODEL_NOT_ALLOWED"


def test_factory_unconfigured_provider_falls_back():
    """Провайдер выбран, но не настроен (нет ключа GigaChat) — отвечает заглушка, в журнале причина."""
    events: list[dict] = []
    settings = load_settings(AGENT_LLM_PROVIDER="gigachat", HW_PROFILE="demo")
    assert make_provider(settings, on_event=events.append).name == "stub-rules"
    assert events[0]["error_code"] == "LLM_NO_KEY"


def test_explicit_key_only_no_env_lookup(monkeypatch):
    """Клиент Claude без ключа не создаётся: SDK не должен искать ключи в окружении сам."""
    monkeypatch.setenv("ANTHROPIC_" + "API_KEY", "sk-env-should-not-be-used")
    provider = ClaudeProvider(SecretStr(""))
    assert provider._client is None


def test_cassette_file_is_plain_jsonl(tmp_path):
    store = CassetteStore(tmp_path)
    store.append("x", simple_request(), LLMResponse(text="t", model="m"))
    line = (tmp_path / "x.jsonl").read_text(encoding="utf-8").strip()
    item = json.loads(line)
    assert set(item) == {"key", "purpose", "last_user", "response"}


def test_factory_role_profile_never_calls_real_model():
    """Запуск роли или теста (профиль не demo/public) — заглушка, даже с ключом (решение lead)."""
    settings = load_settings(AGENT_LLM_PROVIDER="auto", AGENT_CLAUDE_API_KEY="sk-test-not-real", HW_PROFILE="dev-agent")
    assert make_provider(settings).name == "stub-rules"


async def test_claude_prompt_cache_points():
    """Кэш подсказки (docs/13, раздел 4, пункт 5): точка после неизменных инструментов, после основной подсказки
    и на последнем блоке разговора; изменчивая часть подсказки — отдельным блоком после точки."""
    from apps.agent.llm.base import ToolSpec

    fake = FakeMessages(fake_response())
    provider = ClaudeProvider(SecretStr("sk-test"), client=FakeClient(fake))
    tools = [ToolSpec(name=n, description=n, input_schema={"type": "object"}) for n in ("a", "b", "draft")]
    await provider.complete(
        LLMRequest(
            system="основная",
            system_dynamic="\n\nДокументы разговора: № 58.",
            stable_tools=2,
            tools=tools,
            messages=[LLMMessage(role="user", content="сколько денег")],
        )
    )
    params = fake.params
    assert params is not None
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert params["system"][1] == {"type": "text", "text": "Документы разговора: № 58."}
    assert "cache_control" not in params["tools"][0]
    assert params["tools"][1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in params["tools"][2]  # операция записи этого хода — после точки кэша
    last = params["messages"][-1]["content"][-1]
    assert last["text"] == "сколько денег" and last["cache_control"] == {"type": "ephemeral"}


def test_cost_counts_cache_reads_and_writes():
    plain = cost_usd("claude-haiku-5-5", 10_000, 100)
    cached = cost_usd("claude-haiku-5-5", 0, 100, cache_read_tokens=10_000)
    written = cost_usd("claude-haiku-5-5", 0, 100, cache_write_tokens=10_000)
    assert cached < plain < written

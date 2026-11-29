"""Режим повтора (docs/14, раздел 2; пункты 9.6–9.7): ответы модели — из записи по смыслу запроса, без сети."""

from __future__ import annotations

from pathlib import Path

from apps.agent.llm.base import LLMMessage, LLMRequest, LLMResponse, ToolCall
from apps.agent.llm.replay import MeaningReplayProvider, RecordingProvider, ReplayStore, meaning_key
from apps.agent.llm.stub import StubProvider


def _req(user: str, tool_result: str = '{"available": "4870.40"}', doc: str = "doc_a1b2") -> LLMRequest:
    return LLMRequest(
        system="Сегодня 25.11.2026",
        messages=[
            LLMMessage(role="user", content=user),
            LLMMessage(
                role="assistant",
                tool_calls=[ToolCall(id="call_1", name="get_document_status", arguments={"document_id": doc})],
            ),
            LLMMessage(role="tool", content=tool_result, tool_call_id="call_1"),
        ],
        purpose="step",
    )


def test_meaning_key_ignores_bank_answers_and_volatile_ids() -> None:
    a = meaning_key(_req("Что с платежом?", tool_result='{"available": "4870.40"}', doc="doc_a1b2"))
    b = meaning_key(_req("что с платежом", tool_result='{"available": "1.00"}', doc="doc_zz99"))
    assert a == b  # остатки и номер документа другие, смысл тот же
    assert a != meaning_key(_req("Что с выпиской?"))


class _Fake:
    name = "claude"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(text="Платёж № 57 ждёт подписи.", model="claude-haiku-5-5")

    async def health(self) -> str:
        return "рабочий"


async def test_recorded_answer_is_replayed_without_the_model(tmp_path: Path) -> None:
    store = ReplayStore(tmp_path)
    live = _Fake()
    recording = RecordingProvider(live, store, name="demo")
    await recording.complete(_req("Что с платежом?"))
    assert live.calls == 1 and (tmp_path / "demo.jsonl").is_file()

    replay = MeaningReplayProvider(ReplayStore(tmp_path), StubProvider())
    out = await replay.complete(_req("что с платежом", tool_result='{"x": 1}', doc="doc_other"))
    assert out.text == "Платёж № 57 ждёт подписи."
    assert out.model.startswith("запись ") and "claude-haiku-5-5" in out.model  # честно видно, что это повтор
    assert str(out.usage.cost_usd) == "0"


async def test_unknown_request_falls_back_to_the_rules(tmp_path: Path) -> None:
    replay = MeaningReplayProvider(ReplayStore(tmp_path), StubProvider())
    out = await replay.complete(LLMRequest(messages=[LLMMessage(role="user", content="Сколько у меня денег?")]))
    assert out.model.startswith("stub")  # записи нет — отвечают встроенные правила, показ не падает


def test_replay_mode_in_settings_builds_the_replay_provider(tmp_path: Path) -> None:
    from apps.agent.llm.factory import make_provider
    from apps.common.settings import load_settings

    provider = make_provider(load_settings(AGENT_LLM_MODE="replay"), replay_dir=tmp_path)
    assert isinstance(provider, MeaningReplayProvider)


def test_replay_answer_goes_through_all_checks(tmp_path: Path) -> None:
    """Записан только ответ модели: в повторе банк, факты и сверка чисел — настоящие. Текст с числом, которого нет в
    данных банка, не показывается и в повторе."""
    from apps.agent.tests.conftest import make_service

    store = ReplayStore(tmp_path)

    class Liar:
        name = "claude"
        n = 0

        async def complete(self, req: LLMRequest) -> LLMResponse:
            self.n += 1
            if self.n == 1:
                return LLMResponse(
                    tool_calls=[ToolCall(id="c1", name="get_balances", arguments={})],
                    stop_reason="tool_use",
                    model="claude-haiku-5-5",
                )
            return LLMResponse(text="На счёте 999 999,99 BYN.", model="claude-haiku-5-5")

        async def health(self) -> str:
            return "рабочий"

    rec = make_service(tmp_path / "rec", provider=RecordingProvider(Liar(), store, name="demo"))
    with rec.client:
        rec.chat("Сколько у меня денег?")
    svc = make_service(tmp_path / "play", provider=MeaningReplayProvider(ReplayStore(tmp_path), StubProvider()))
    with svc.client:
        resp = svc.chat("Сколько у меня денег?")
    assert "999 999,99" not in resp["summary"]  # сверка чисел работает и в повторе
    assert resp["summary_source"] == "template"
    assert "запись " in svc.journal_text()  # в журнале — пометка «ответ из записи»

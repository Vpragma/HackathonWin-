"""Слова про кнопку, которой может не быть, до человека не доходят (круг 2 проверяющих, 48). Правило — в
`apps/agent/explain/tests/test_button_words.py`, здесь — весь путь ответа."""

from __future__ import annotations

from apps.agent.explain.tests.test_button_words import HEDGED
from apps.agent.llm.base import LLMRequest, LLMResponse, ToolCall


class Model:
    name = "claude-test"

    def __init__(self, say: str) -> None:
        self.say = say

    async def complete(self, req: LLMRequest) -> LLMResponse:
        if not any(m.role == "tool" for m in req.messages):
            calls = [ToolCall(id="c1", name="get_balances", arguments={})]
            return LLMResponse(text="", tool_calls=calls, model=self.name)
        return LLMResponse(text=self.say, tool_calls=[], model=self.name)


def test_the_screen_never_gets_a_hedged_button(svc):
    """Модель написала про кнопку, «если она там появилась», — в ответе этих слов нет, а сам ответ остался."""
    svc.app.state.agent.orchestrator.provider = Model(f"Остатки по счетам — в карточке. {HEDGED}")
    answer = svc.chat("сколько денег на счетах, расскажи подробно")
    assert answer["kind"] == "answer" and answer["summary"] and "кнопк" not in answer["summary"]

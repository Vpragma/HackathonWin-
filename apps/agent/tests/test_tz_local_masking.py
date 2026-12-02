"""Банк из ТЗ и локальная модель (адрес 127.0.0.1 — «внутри контура»): в неё тоже уходят метки, а не имена, УНП и счета.

Модель в контуре банка не повод отдавать ей данные открытым текстом: обезличивание одно для всех моделей (слово человека
03.12 02:47). Модель вызывает поиск контрагента — в результате операции и во всех запросах к модели только метки.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest

from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)

REAL = re.compile(r"ООО [А-ЯЁ][а-яё]+|Васин\w*|BY\d{2}[A-Z0-9]{8,}|(?<!\d)\d{9}(?!\d)")


@pytest.mark.parametrize("cloud", [False, True], ids=["контур закрыт", "контур открыт"])
def test_local_model_gets_labels_not_names_unp_or_accounts(tmp_path, cloud) -> None:
    sent: list[dict] = []

    def reply(message: dict) -> httpx.Response:
        return httpx.Response(200, json={"model": "qwen2.5:7b", "choices": [{"message": message}]})

    def ollama(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        if body["messages"][-1]["role"] == "user":
            find = {"name": "find_counterparty", "arguments": '{"query": "Альфа"}'}
            call = {"id": "c1", "type": "function", "function": find}
            return reply({"role": "assistant", "content": None, "tool_calls": [call]})
        return reply({"role": "assistant", "content": "Нашёл."})

    local = OpenAICompatProvider("http://127.0.0.1:11434/v1", "qwen2.5:7b", transport=httpx.MockTransport(ollama))
    site = TzSite(tmp_path, provider=local, **({"HW_TZ_CLOUD_MODEL": True} if cloud else {}))
    with site.http:
        site.chat("Чем ты можешь помочь моему бизнесу?")
    talk = json.dumps([m for b in sent for m in b["messages"] if m["role"] != "system"], ensure_ascii=False)
    tool = [m["content"] for b in sent for m in b["messages"] if m["role"] == "tool"]
    assert tool, "модель вызвала операцию и получила её результат"
    assert not REAL.findall(talk), REAL.findall(talk)[:5]
    for label in ("[КОНТРАГЕНТ_", "[УНП_", "[СЧЁТ_"):
        assert label in tool[-1], tool[-1][:300]

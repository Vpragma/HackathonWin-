"""Экзамен на своей модели (03.12 07:55): пульт включал «Локальную» модель, а экзамен её не знал — прогон шёл на
заглушке, и провалы заглушки выдавались за провалы Qwen. Теперь `--provider local` гоняет корпус на той же модели.

Сервер модели здесь — маленький сервер на 127.0.0.1 в этом же процессе: отвечает как Ollama (`/v1/chat/completions`).
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from apps.agent.admin.exam import Exams
from apps.common.settings import load_settings


class FakeOllama(BaseHTTPRequestHandler):
    """Первый ход — вызов get_balances, после результата операции — короткий текст без чисел."""

    calls: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 — имя задаёт http.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.calls.append(body)
        tool_done = any(m.get("role") == "tool" for m in body.get("messages", []))
        if tool_done:
            message = {"role": "assistant", "content": "Остатки на счетах показаны."}
        else:
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "get_balances", "arguments": "{}"}}]}  # fmt: skip
        out = json.dumps({"choices": [{"message": message, "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()  # fmt: skip
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture
def ollama():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    FakeOllama.calls = []
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def test_corpus_runs_on_the_local_model_not_on_the_stub(ollama, monkeypatch) -> None:
    from evals.runner.corpus import load_corpus, run_corpus
    from evals.runner.inprocess import make_harness

    monkeypatch.setenv("HW_LIVE_LLM", "1")
    monkeypatch.setenv("AGENT_OPENAI_COMPAT_URL", ollama)
    monkeypatch.setenv("AGENT_OPENAI_COMPAT_MODEL", "qwen2.5:7b")
    items, _ = load_corpus()
    picked = [it for it in items if it.id == "H-003"]  # «сколько там у меня»: заглушка её не узнаёт
    results = run_corpus(picked, lambda: make_harness(provider="local"), draft_ops=set())
    assert FakeOllama.calls, "к своей модели не обратились: прогон шёл бы на заглушке"
    assert FakeOllama.calls[0]["model"] == "qwen2.5:7b"
    details = [d for t in results[0].turns for d in t.details]
    # операцию вызвала своя модель (заглушка эту фразу не узнаёт и не вызвала бы ничего)
    assert not any("нет операции" in d for d in details), details


def test_local_needs_a_local_server(monkeypatch, tmp_path: Path) -> None:
    from evals.runner.inprocess import HarnessUnavailable, local_settings

    monkeypatch.setenv("HW_LIVE_LLM", "1")
    monkeypatch.setenv("AGENT_OPENAI_COMPAT_MODEL", "qwen2.5:7b")
    monkeypatch.setenv("AGENT_OPENAI_COMPAT_URL", "https://models.example.com/v1")
    with pytest.raises(HarnessUnavailable):
        local_settings(tmp_path)
    monkeypatch.delenv("HW_LIVE_LLM")
    monkeypatch.setenv("AGENT_OPENAI_COMPAT_URL", "http://127.0.0.1:11434/v1")
    with pytest.raises(HarnessUnavailable):
        local_settings(tmp_path)


def test_exam_offers_the_local_model_and_passes_its_address(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HW_LIVE_LLM", "1")

    class NoState:
        def exams(self) -> list:
            return []

    local = load_settings(HW_DATA_DIR=str(tmp_path), AGENT_OPENAI_COMPAT_URL="http://127.0.0.1:11434/v1",
                          AGENT_OPENAI_COMPAT_MODEL="qwen2.5:7b", AGENT_CLAUDE_API_KEY=None)  # fmt: skip
    exams = Exams(local, NoState(), None, tmp_path)  # type: ignore[arg-type]
    assert "local" in exams.models()
    assert Exams._model("local") == ["--provider", "local"]
    env = exams._local_env()
    assert env["AGENT_OPENAI_COMPAT_URL"] == "http://127.0.0.1:11434/v1"
    assert env["AGENT_OPENAI_COMPAT_MODEL"] == "qwen2.5:7b"
    outside = local.model_copy(update={"openai_compat_url": "https://models.example.com/v1"})
    assert "local" not in Exams(outside, NoState(), None, tmp_path).models()  # type: ignore[arg-type]
    assert os.environ.get("ANTHROPIC_API_KEY") is None

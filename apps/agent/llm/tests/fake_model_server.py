"""Подставной сервер модели на настоящем сокете, внутри процесса теста: API Chat Completions (локальная модель) и
GigaChat (вход OAuth + ответы). Отвечает по записанному плану, умеет медлить, обрывать связь и присылать мусор.

Наружу не ходит и наружу не виден: только 127.0.0.1 и случайный свободный порт; гаснет вместе с тестом.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass
class Raw:
    """Ответ как есть: статус и тело — в том числе не JSON."""

    status: int
    body: str = ""
    kind: str = "application/json"


@dataclass
class Slow:
    """Ответ с задержкой — дольше, чем ждёт клиент."""

    seconds: float


@dataclass
class Drop:
    """Обрыв связи: соединение закрыто без ответа."""


@dataclass
class Cut:
    """Обрыв посреди ответа: обещано больше, чем прислано."""

    body: str = '{"choices": [{"mess'


Reply = dict[str, Any] | Raw | Slow | Drop | Cut | Callable[[dict[str, Any]], Any]


@dataclass
class Seen:
    path: str
    headers: dict[str, str]
    text: str

    @property
    def body(self) -> dict[str, Any]:
        return json.loads(self.text)


@dataclass
class FakeModelServer:
    """Сервер на время теста: `with FakeModelServer(plan) as server`. План кончился — повторяется последний ответ."""

    plan: list[Reply] = field(default_factory=list)
    tokens: list[Reply] = field(default_factory=list)  # ответы сервиса входа GigaChat
    seen: list[Seen] = field(default_factory=list)
    logins: list[Seen] = field(default_factory=list)
    models: Reply = field(default_factory=lambda: {"data": [{"id": "m"}]})

    def __enter__(self) -> FakeModelServer:
        server = self
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                return None

            def _take(self, queue: list[Reply]) -> Reply:
                with lock:
                    return queue.pop(0) if len(queue) > 1 else queue[0] if queue else Raw(500, "план пуст")

            def _send(self, reply: Any, said: dict[str, Any]) -> None:
                if callable(reply):
                    reply = reply(said)
                if isinstance(reply, Slow):
                    time.sleep(reply.seconds)
                    reply = Raw(200, "{}")
                if isinstance(reply, Drop):
                    self.close_connection = True
                    return
                if isinstance(reply, dict):
                    reply = Raw(200, json.dumps(reply, ensure_ascii=False))
                cut = isinstance(reply, Cut)
                raw = reply.body.encode("utf-8")
                try:
                    self.send_response(200 if cut else reply.status)
                    self.send_header("Content-Type", "application/json" if cut else reply.kind)
                    self.send_header("Content-Length", str(len(raw) + (100 if cut else 0)))
                    self.send_header("Connection", "close")  # погашенный сервер не отвечает и по старой связи
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    return  # клиент не дождался — так и задумано
                if cut:
                    self.close_connection = True

            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                text = self.rfile.read(size).decode("utf-8")
                seen = Seen(self.path, {k.lower(): v for k, v in self.headers.items()}, text)
                if self.path.endswith("/oauth"):
                    server.logins.append(seen)
                    self._send(self._take(server.tokens), {})
                    return
                server.seen.append(seen)
                self._send(self._take(server.plan), seen.body)

            def do_GET(self) -> None:
                self._send(server.models, {})

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._http.daemon_threads = True
        self._thread = threading.Thread(target=self._http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._http.shutdown()
        self._http.server_close()
        self._thread.join(timeout=5)

    @property
    def root(self) -> str:
        return f"http://127.0.0.1:{self._http.server_address[1]}"

    def sent(self) -> str:
        """Всё, что ушло в модель, одной строкой: по ней ищем личные данные и лишние инструменты."""
        return "\n".join(s.text for s in self.seen)


# --- ответы двух форматов -----------------------------------------------------------------------------------------
def openai_call(name: str, **arguments: Any) -> dict[str, Any]:
    call = {"id": f"call_{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}  # fmt: skip
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    return {"model": "local", "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 20}}  # fmt: skip


def openai_text(text: str, finish: str = "stop") -> dict[str, Any]:
    message = {"role": "assistant", "content": text}
    return {"model": "local", "choices": [{"index": 0, "finish_reason": finish, "message": message}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 15}}  # fmt: skip


def giga_call(name: str, **arguments: Any) -> dict[str, Any]:
    message = {"role": "assistant", "content": "", "functions_state_id": f"state-{name}",
               "function_call": {"name": name, "arguments": arguments}}  # fmt: skip
    return {"model": "GigaChat", "choices": [{"index": 0, "finish_reason": "function_call", "message": message}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 20}}  # fmt: skip


def giga_text(text: str, finish: str = "stop") -> dict[str, Any]:
    message = {"role": "assistant", "content": text}
    return {"model": "GigaChat", "choices": [{"index": 0, "finish_reason": finish, "message": message}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 15}}  # fmt: skip


def token(value: str = "tok-1", lives_s: float = 1800) -> dict[str, Any]:
    return {"access_token": value, "expires_at": int((time.time() + lives_s) * 1000)}

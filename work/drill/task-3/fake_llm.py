"""Подставной сервер модели «Зубр-Ассист»: протокол Chat Completions, как у OpenAI. Всё вымышлено, наружу не ходит.

    $env:DRILL_LLM_PORT = "8345"                     # порт, по умолчанию 8345
    python fake_llm.py                               # http://127.0.0.1:8345/gateway/llm/v2

Чем отличается от привычного: путь начинается с /gateway/llm/v2; ответ идёт 1,5 секунды; каждый пятый запрос — 429
с Retry-After; каждый седьмой — болтовня без вызова инструмента; аргументы вызова приходят объектом, а не строкой.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PREFIX = "/gateway/llm/v2"
MODEL = "zubr-assist-1"
GATE = "zubr-demo-4471"  # пропуск учебного сервера, он же в TASK.md
CHATTER = "Не волнуйтесь, у вас на счёте 12 345,67 BYN, платёж уже ушёл."  # болтает и выдумывает
PAY = re.compile(r"\b(заплат|оплат|перевед|перечисл)", re.IGNORECASE)
MONEY = re.compile(r"\b(денег|деньг|остат|баланс)", re.IGNORECASE)
MOVES = re.compile(r"\b(выписк|операци|пришл|ушл|потрат|расход)", re.IGNORECASE)


def decide(body: dict[str, Any]) -> tuple[str, dict[str, Any]] | str:
    """Что ответила бы простая модель: имя инструмента с аргументами или текст."""
    tools = {t["function"]["name"] for t in body.get("tools") or []}
    messages = body.get("messages") or []
    last = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    text = str(messages[last].get("content") or "") if last >= 0 else ""
    called = [c["function"]["name"] for m in messages[last + 1 :] if m.get("role") == "assistant"
              for c in m.get("tool_calls") or []]  # fmt: skip
    results = [str(m.get("content") or "") for m in messages[last + 1 :] if m.get("role") == "tool"]
    if PAY.search(text):
        label = re.search(r"\[[А-ЯЁA-Z_]+\d*\]", text)
        name = re.search(r"(?:заплат|оплат|перевед|перечисл)\w*\s+(\S+)", text, re.IGNORECASE)
        who = label.group() if label else name.group(1) if name else text
        if "find_counterparty" in tools and "find_counterparty" not in called:
            return "find_counterparty", {"query": who}
        amount = re.search(r"\d[\d ]*(?:[.,]\d{1,2})?", text.replace(who, ""))
        why = re.search(r"\bза\s+(.+)$", text)
        if "create_payment_draft" in tools and "create_payment_draft" not in called and amount:
            found = re.search(r'"(?:counterparty_)?id"\s*:\s*"([^"]+)"', results[-1]) if results else None
            party = label.group() if label else found.group(1) if found else who
            return "create_payment_draft", {
                "counterparty_id": party,
                "amount": amount.group().replace(" ", "").replace(",", "."),
                "purpose": f"Оплата за {why.group(1)}" if why else "Оплата",
            }
        return "Готово, посмотрите карточку." if called else "Кому и сколько заплатить?"
    if MONEY.search(text) and "get_balances" in tools and "get_balances" not in called:
        return "get_balances", {}
    if MOVES.search(text) and "search_transactions" in tools and "search_transactions" not in called:
        period = re.search(r"\bза\s+[^,.?!]+", text)
        return "search_transactions", {"period": period.group() if period else "за месяц"}
    return "Готово, показал ниже." if called else "Чем помочь?"


class ZubrServer:
    """`with ZubrServer(port=0) as s: s.url` — сервер в потоке; `s.force` — что ответить на следующие запросы."""

    def __init__(self, port: int = 0, *, delay_s: float = 1.5, every_429: int = 5, every_text: int = 7) -> None:
        self.delay_s, self.every_429, self.every_text = delay_s, every_429, every_text
        self.seen: list[dict[str, Any]] = []  # {"path", "authorized", "body"} всех запросов
        self.force: list[str] = []  # "ok" | "429" | "text" | "500" — по одному на запрос, вместо счётчиков
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self._httpd.daemon_threads = True

    @property
    def port(self) -> int:
        return self._httpd.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}{PREFIX}"

    def __enter__(self) -> ZubrServer:
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def serve_forever(self) -> None:
        self._httpd.serve_forever()

    def behave(self) -> str:
        with self._lock:
            if self.force:
                return self.force.pop(0)
            n = len(self.seen)
            if self.every_429 and n % self.every_429 == 0:
                return "429"
            return "text" if self.every_text and n % self.every_text == 0 else "ok"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                return None

            def _send(self, status: int, body: dict[str, Any], extra: dict[str, str] | None = None) -> None:
                raw = json.dumps(body, ensure_ascii=False).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    for k, v in (extra or {}).items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    return  # клиент не дождался ответа

            def _fail(self, status: int, code: str, text: str, extra: dict[str, str] | None = None) -> None:
                self._send(status, {"error": {"code": code, "message": text}}, extra)

            def _allowed(self) -> bool:
                return self.headers.get("Authorization") == f"Bearer {GATE}"

            def do_GET(self) -> None:
                if self.path != f"{PREFIX}/models":
                    self._fail(404, "unknown_route", f"Нет такого адреса. Работаем по {PREFIX}/…")
                elif not self._allowed():
                    self._fail(401, "bad_pass", "Пропуск не подходит")
                else:
                    self._send(200, {"object": "list", "data": [{"id": MODEL, "object": "model"}]})

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    body = json.loads(raw or b"{}")
                except ValueError:
                    body = {}
                with server._lock:
                    server.seen.append({"path": self.path, "authorized": self._allowed(), "body": body})
                if self.path != f"{PREFIX}/chat/completions":
                    self._fail(404, "unknown_route", f"Нет такого адреса. Работаем по {PREFIX}/…")
                    return
                if not self._allowed():
                    self._fail(401, "bad_pass", "Пропуск не подходит")
                    return
                if body.get("model") != MODEL:
                    self._fail(404, "model_not_found", f"Есть только модель {MODEL}")
                    return
                how = server.behave()
                if how == "429":
                    self._fail(429, "too_many_requests", "Слишком часто, подождите", {"Retry-After": "1"})
                    return
                if how == "500":
                    self._fail(500, "internal", "Внутренняя ошибка")
                    return
                time.sleep(server.delay_s)
                said = CHATTER if how == "text" else decide(body)
                self._send(200, answer(said, len(raw)))

        return Handler


def answer(said: tuple[str, dict[str, Any]] | str, size: int) -> dict[str, Any]:
    if isinstance(said, str):
        message, finish = {"role": "assistant", "content": said}, "stop"
    else:
        name, args = said
        call = {"id": f"call_{time.time_ns()}", "type": "function", "function": {"name": name, "arguments": args}}
        message, finish = {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
    used = {"prompt_tokens": size // 4, "completion_tokens": 40, "total_tokens": size // 4 + 40}
    return {
        "id": f"chatcmpl-{time.time_ns()}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL,
        "choices": [{"index": 0, "finish_reason": finish, "message": message}],
        "usage": used,
    }


if __name__ == "__main__":
    ZubrServer(int(os.environ.get("DRILL_LLM_PORT") or 8345)).serve_forever()

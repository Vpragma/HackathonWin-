"""Запросы и ответы банка по ходу — чтобы показать, «как помощник спросил банк» (docs/21, часть 2, пункт 4).

Переходник (`HttpBank`) записывает сюда то, что правда ушло в банк и пришло из него: метод, адрес, тело, статус, тело
ответа — в формате этого банка. Заголовков в записи нет вообще: ни пропуска, ни служебных ключей, ни ключа
идемпотентности. Подпись идёт другим переходником и сюда не попадает. Длинное обрезано, хранятся последние 200 ходов,
только в памяти. Отдаёт запись `GET /v1/chat/turns/{trace_id}/wire` — только владельцу хода.
"""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from contextvars import ContextVar
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlsplit

MAX_TURNS = 200
MAX_EXCHANGES = 40
MAX_ROWS = 5
MAX_TEXT = 300
MAX_BODY = 12_000
MAX_DEPTH = 8
# имена полей, которых в показанном теле не бывает: пропуска, коды и ключи (на случай, если банк их пришлёт)
SECRET_KEYS = ("token", "secret", "password", "code_hash", "sessionkey", "session_key", "authorization", "otp")
SECRET_EXACT = frozenset({"code", "pin", "cvv"})
HIDDEN = "скрыто"


# Метод общего контракта, который сейчас зовут («list_accounts»): ставит обёртка шлюза на время вызова.
OPERATION: ContextVar[str] = ContextVar("hw_wire_operation", default="")


def _secret(key: str) -> bool:
    low = key.lower()
    return low in SECRET_EXACT or any(part in low for part in SECRET_KEYS)


def shorten(value: Any, depth: int = 0) -> tuple[Any, bool]:
    """Тело для показа: списки — до пяти строк, строки — до 300 знаков, секретов нет. Второе — обрезано ли что-то."""
    if depth > MAX_DEPTH:
        return "…", True
    if isinstance(value, dict):
        cut = False
        out: dict[str, Any] = {}
        for key, item in value.items():
            # «code» — код подписи, но и код продукта; в справочниках банка он нужен, поэтому прячем только цифры кода
            if _secret(str(key)) and not (str(key).lower() == "code" and not _looks_like_otp(item)):
                out[str(key)] = HIDDEN
                continue
            out[str(key)], was = shorten(item, depth + 1)
            cut = cut or was
        return out, cut
    if isinstance(value, list):
        rows, cut = [], False
        for item in value[:MAX_ROWS]:
            row, was = shorten(item, depth + 1)
            rows.append(row)
            cut = cut or was
        if len(value) > MAX_ROWS:
            rows.append({"…": f"ещё {len(value) - MAX_ROWS}"})
            cut = True
        return rows, cut
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…", True
    return value, False


def _looks_like_otp(value: Any) -> bool:
    return isinstance(value, str) and value.isdigit() and len(value) == 6


def _body(value: Any) -> tuple[Any, bool]:
    if value is None:
        return None, False
    body, cut = shorten(value)
    text = json.dumps(body, ensure_ascii=False, default=str)
    if len(text) > MAX_BODY:
        return text[:MAX_BODY] + "…", True
    return body, cut


class WireLog:
    """Кольцо последних ходов: trace_id → обмены с банком по порядку."""

    def __init__(self, max_turns: int = MAX_TURNS) -> None:
        self.max_turns = max_turns
        self._turns: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, trace_id: str | None, *, api: str, at: datetime, ms: float, method: str, url: str, params: Any,
            request: Any, status: int, response: Any, request_id: str = "") -> None:  # fmt: skip
        if not trace_id:
            return
        parts = urlsplit(str(url))
        pairs = [*parse_qsl(parts.query), *(params.items() if isinstance(params, dict) else params or [])]
        query = {str(k): HIDDEN if _secret(str(k)) else str(v)[:MAX_TEXT] for k, v in pairs}
        sent, cut_a = _body(request)
        got, cut_b = _body(response)
        with self._lock:
            turn = self._turns.get(trace_id)
            if turn is None:
                turn = {"trace_id": trace_id, "api": api, "exchanges": [], "dropped": 0}
                self._turns[trace_id] = turn
                while len(self._turns) > self.max_turns:
                    self._turns.popitem(last=False)
            self._turns.move_to_end(trace_id)
            if len(turn["exchanges"]) >= MAX_EXCHANGES:
                turn["dropped"] += 1
                return
            turn["exchanges"].append(
                {
                    "n": len(turn["exchanges"]) + 1,
                    "at": at.isoformat(),
                    "ms": int(ms),
                    "operation": OPERATION.get(),
                    "method": method,
                    "path": parts.path,
                    "query": query,
                    "request": sent,
                    "status": status,
                    "response": got,
                    "truncated": cut_a or cut_b,
                    # номер запроса, который банк пишет в свой журнал (X-Request-ID): есть не у каждого банка
                    **({"request_id": request_id} if request_id else {}),
                }
            )

    def turn(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            found = self._turns.get(trace_id)
            return {**found, "exchanges": list(found["exchanges"])} if found is not None else None

    def __len__(self) -> int:
        return len(self._turns)

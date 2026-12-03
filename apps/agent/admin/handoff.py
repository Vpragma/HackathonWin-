"""Обращения: оператор банка в том же разговоре (docs/20, часть 1, раздел 3 и часть 2, пункт 1).

Клиент попросил человека или помощник не справился — разговор встаёт в очередь с кратким изложением. Оператор берёт
обращение и пишет в тот же разговор; пока он на связи, реплики клиента помощник не разбирает. «Вернуть помощнику» —
и разговор продолжается с ним. Оператор ничего не подписывает и документов не готовит: у него только слова.

Коды, пароли и ПИН сотрудник у клиента не спрашивает: такое сообщение не уходит (`code_guard.py`), а попытка видна
офицеру безопасности. Состояние — в памяти сервиса, как и сами разговоры. В журнал идут события `handoff` без текста сообщений.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from apps.agent.admin.state import new_id

WAITING, ACTIVE, CLOSED = "waiting", "active", "closed"
KEPT = 500  # сколько обращений помнит сервис: старые закрытые забываются


@dataclass
class Message:
    n: int
    at: datetime
    author: str  # client | operator | system
    text: str
    name: str = ""


@dataclass
class Handoff:
    id: str
    session_id: str
    client_id: str
    user: str
    client_name: str
    channel: str
    reason: str  # asked — клиент попросил; failed — помощник не справился
    summary: str
    at: datetime
    status: str = WAITING
    operator_id: str = ""
    operator_name: str = ""
    taken_at: datetime | None = None
    closed_at: datetime | None = None
    messages: list[Message] = field(default_factory=list)
    opened_by: set[str] = field(default_factory=set)  # кто из сотрудников уже открывал: запись в журнале — один раз
    seen_n: int = 0  # до какого сообщения клиент уже видел разговор на своём экране
    # личные данные клиента оператор видит только с его согласия (03.12): до того имена, УНП, счета и телефоны — метками
    revealed: bool = False
    reveal_asked: bool = False  # оператор попросил раскрыть данные, клиент ещё не ответил

    @property
    def unread(self) -> int:
        """Сколько ответов сотрудника клиент ещё не видел."""
        return sum(m.author == "operator" and m.n > self.seen_n for m in self.messages)

    def mark_seen(self) -> None:
        """Клиент видит весь разговор: экран его только что спросил."""
        self.seen_n = len(self.messages)

    def say(self, author: str, text: str, at: datetime, name: str = "") -> Message:
        msg = Message(len(self.messages) + 1, at, author, text, name)
        self.messages.append(msg)
        return msg


class HandoffStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, Handoff] = {}
        self._misses: dict[str, int] = {}  # сколько раз подряд помощник не справился в этом разговоре
        self._reasons: dict[str, str] = {}  # что не так — словами клиента, как написал; в базе оценок они обезличены

    def open(self, *, session_id: str, client_id: str, user: str, client_name: str, channel: str, reason: str, summary: str,
             at: datetime) -> tuple[Handoff, bool]:  # fmt: skip
        """Новое обращение; если разговор уже в очереди или у оператора — то же самое (второй раз не заводим)."""
        with self._lock:
            current = self.of_session(session_id)
            if current is not None:
                return current, False
            item = Handoff(new_id("hof"), session_id, client_id, user, client_name, channel, reason, summary, at)
            self._items[item.id] = item
            closed = [k for k, h in self._items.items() if h.status == CLOSED]
            for old in closed[: max(0, len(self._items) - KEPT)]:
                del self._items[old]
            return item, True

    def keep_reason(self, trace_id: str, text: str) -> None:
        """Причина под «пальцем вниз» — для сотрудника, который ведёт этот разговор. Только в памяти, как и сам разговор."""
        with self._lock:
            self._reasons[trace_id] = text
            while len(self._reasons) > KEPT:
                del self._reasons[next(iter(self._reasons))]

    def reason(self, trace_id: str) -> str:
        return self._reasons.get(trace_id, "")

    def miss(self, session_id: str) -> int:
        """Помощник не справился ещё раз. Сколько это раз подряд."""
        with self._lock:
            self._misses[session_id] = self._misses.get(session_id, 0) + 1
            return self._misses[session_id]

    def clear(self, session_id: str) -> None:
        """Помощник справился или разговор уже у сотрудника: счёт начинается заново."""
        with self._lock:
            self._misses.pop(session_id, None)

    def get(self, handoff_id: str) -> Handoff | None:
        return self._items.get(handoff_id)

    def of_session(self, session_id: str) -> Handoff | None:
        """Открытое обращение этого разговора: в очереди или у оператора."""
        with self._lock:
            return next((h for h in self._items.values() if h.session_id == session_id and h.status != CLOSED), None)

    def last_of_session(self, session_id: str) -> Handoff | None:
        with self._lock:
            found = [h for h in self._items.values() if h.session_id == session_id]
            return found[-1] if found else None

    def of_client(self, client_id: str) -> list[Handoff]:
        """Обращения клиента по порядку: из любого его разговора."""
        with self._lock:
            return [h for h in self._items.values() if h.client_id == client_id]

    def past_of_session(self, session_id: str) -> list[Handoff]:
        """Законченные разговоры с сотрудником в этом чате, кроме последнего обращения."""
        with self._lock:
            found = [h for h in self._items.values() if h.session_id == session_id]
            return [h for h in found[:-1] if h.status == CLOSED]

    def items(self) -> list[Handoff]:
        with self._lock:
            # кто ждёт дольше — первый; законченные — с последнего
            order = {WAITING: 0, ACTIVE: 1, CLOSED: 2}
            return sorted(self._items.values(), key=lambda h: (order[h.status], h.at.timestamp() * (-1 if h.status == CLOSED else 1)))

    def waiting(self) -> int:
        """Сколько клиентов ждут сотрудника: у кого два разговора в очереди — тот один (в списке он одной строкой)."""
        with self._lock:
            return len({h.client_id for h in self._items.values() if h.status == WAITING})

    def take(self, item: Handoff, operator_id: str, operator_name: str, at: datetime) -> bool:
        with self._lock:
            if item.status != WAITING:
                return False
            item.status, item.operator_id, item.operator_name, item.taken_at = ACTIVE, operator_id, operator_name, at
            return True

    def release(self, operator_id: str) -> list[Handoff]:
        """Сотрудник ушёл, не вернув разговоры: они снова в очереди, клиент без ответа не остаётся."""
        with self._lock:
            mine = [h for h in self._items.values() if h.status == ACTIVE and h.operator_id == operator_id]
            for item in mine:
                item.status, item.operator_id, item.operator_name, item.taken_at = WAITING, "", "", None
            return mine

    def close(self, item: Handoff, at: datetime) -> bool:
        with self._lock:
            if item.status == CLOSED:
                return False
            item.status, item.closed_at = CLOSED, at
            return True


def view(item: Handoff, *, full: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": item.id, "session_id": item.session_id, "client_id": item.client_id, "user": item.user, "name": item.client_name,
        "channel": item.channel, "reason": item.reason, "summary": item.summary, "at": item.at.isoformat(), "status": item.status,
        "operator": item.operator_name, "operator_id": item.operator_id,
        "taken_at": item.taken_at.isoformat() if item.taken_at else None,
        "closed_at": item.closed_at.isoformat() if item.closed_at else None, "messages_count": len(item.messages),
        "revealed": item.revealed, "reveal_asked": item.reveal_asked,
    }  # fmt: skip
    if full:
        out["messages"] = messages(item)
    return out


def client_view(item: Handoff, after: int = 0) -> dict[str, Any]:
    """Что видит клиент: кто с ним говорит, что сказано и когда сотрудник вошёл — изложения и служебного здесь нет."""
    return {
        "id": item.id, "status": item.status, "operator": item.operator_name, "at": item.at.isoformat(),
        "started_at": (item.taken_at or item.at).isoformat(), "messages": messages(item, after),
        "revealed": item.revealed, "reveal_asked": item.reveal_asked,
    }  # fmt: skip


def messages(item: Handoff, after: int = 0) -> list[dict[str, Any]]:
    return [
        {"n": m.n, "at": m.at.isoformat(), "author": m.author, "text": m.text, "name": m.name}
        for m in item.messages if m.n > after
    ]  # fmt: skip

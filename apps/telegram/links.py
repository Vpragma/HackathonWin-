"""Привязка чата Telegram к клиенту банка — одноразовым кодом, который выдаёт интернет-банк вошедшему человеку.

Текстом «я ИП такой-то» привязаться нельзя: личность приходит только из пропуска, с которым человек вошёл в банк
и нажал «Привязать Telegram». Пропуск хранится в памяти сервиса помощника, на диск и в журнал не попадает.
"""

from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta

LINK_TTL = timedelta(minutes=10)


@dataclass
class Watch:
    """Следящая задача (apps/telegram/notify.py) о своей привязке: только в памяти, вместе с пропуском."""

    ready: set[str] = field(default_factory=set)  # о чём уже снято начало отсчёта: прежнее — не новость
    expired: bool = False  # пропуск истёк или отозван: больше не читаем, пока человек не привяжет телефон заново
    blocked: bool = False  # человек остановил бота в Telegram: молчим, пока он сам не напишет


@dataclass
class Binding:
    client_id: str
    user_label: str
    client_name: str
    access_token: str = field(repr=False)
    session_id: str | None = None
    last_card_url: str | None = None
    telegram_user_id: int | None = None  # кто именно привязал: сообщения от других отправителей — как без привязки
    bank: str | None = None  # банк, в который человек вошёл, когда нажал «Привязать Telegram»
    stand: bool = False  # участник стенда для жюри: свой учебный ИП, пределы, счётчики (apps/telegram/stand.py)
    linked_at: datetime | None = None  # когда привязали: что случилось раньше — для «помощник пишет первым» не новость
    seen_at: datetime | None = None  # когда человек последний раз писал боту
    watch: Watch = field(default_factory=Watch, repr=False, compare=False)


@dataclass
class _Pending:
    binding: Binding
    expires_at: datetime


class LinkStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._codes: dict[str, _Pending] = {}
        self._chats: dict[int, Binding] = {}

    def issue(self, binding: Binding, now: datetime) -> tuple[str, datetime]:
        """Одноразовый код привязки для вошедшего человека. Живёт десять минут."""
        code = secrets.token_urlsafe(12)  # годится для ссылки t.me/<бот>?start=<код>
        expires = now + LINK_TTL
        with self._lock:
            self._codes = {c: p for c, p in self._codes.items() if p.expires_at > now}
            self._codes[code] = _Pending(binding, expires)
        return code, expires

    def redeem(self, code: str, chat_id: int, user_id: int, now: datetime) -> Binding | None:
        """Привязать личный чат и его отправителя по коду. Код одноразовый; просроченный или чужой — None."""
        with self._lock:
            pending = self._codes.pop(code, None)
            if pending is None or pending.expires_at <= now:
                return None
            binding = Binding(
                client_id=pending.binding.client_id,
                user_label=pending.binding.user_label,
                client_name=pending.binding.client_name,
                access_token=pending.binding.access_token,
                telegram_user_id=user_id,
                bank=pending.binding.bank,
                linked_at=now,
                seen_at=now,
            )
            self._chats.pop(chat_id, None)  # последний привязанный чат — в конце: телефон у клиента один
            self._chats[chat_id] = binding
            return binding

    def bind(self, chat_id: int, binding: Binding) -> None:
        """Привязка без кода из интернет-банка — только для участника стенда, который вошёл по коду стенда."""
        with self._lock:
            self._chats[chat_id] = binding

    def get(self, chat_id: int, user_id: int | None) -> Binding | None:
        """Привязка чата — только для того отправителя, который её сделал."""
        with self._lock:
            binding = self._chats.get(chat_id)
        if binding is None or user_id is None or binding.telegram_user_id != user_id:
            return None
        return binding

    def targets(self) -> list[tuple[int, Binding]]:
        """Кому помощник может написать первым: телефон у клиента один — чат, привязанный последним. Участников
        стенда здесь нет: телефона они не привязывали."""
        with self._lock:
            last = {b.client_id: (chat, b) for chat, b in self._chats.items() if not b.stand}
            return list(last.values())

    def holds(self, chat_id: int, binding: Binding) -> bool:
        """Этот чат всё ещё привязан, и именно этой привязкой."""
        with self._lock:
            return self._chats.get(chat_id) is binding

    def unlink_stand(self) -> int:
        """Сброс стенда: привязки участников снимаются, обычные привязки остаются."""
        with self._lock:
            gone = [chat for chat, b in self._chats.items() if b.stand]
            for chat in gone:
                del self._chats[chat]
            return len(gone)

    def by_client(self) -> dict[str, int]:
        """Сколько чатов привязал каждый клиент — для списка клиентов в пульте банка. Номеров чатов здесь нет."""
        with self._lock:
            out: dict[str, int] = {}
            for b in self._chats.values():
                out[b.client_id] = out.get(b.client_id, 0) + 1
            return out

    def chats_of(self, client_id: str, session_id: str) -> list[int]:
        """Чаты, в которых идёт этот разговор этого клиента: туда приходят слова сотрудника банка."""
        with self._lock:
            return [c for c, b in self._chats.items() if b.client_id == client_id and b.session_id == session_id]

    def unlink_client(self, client_id: str) -> int:
        with self._lock:
            gone = [chat for chat, b in self._chats.items() if b.client_id == client_id]
            for chat in gone:
                del self._chats[chat]
            self._codes = {c: p for c, p in self._codes.items() if p.binding.client_id != client_id}
            return len(gone)

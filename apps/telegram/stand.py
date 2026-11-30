"""Стенд для жюри (docs/15, раздел 1): человек из жюри наводит телефон на QR, пишет боту и пробует помощника сам.

- Вход — только по коду стенда из QR (`/start <код>`); код меняется кнопкой «Выпустить новый», старый гаснет.
- У каждого участника свой учебный ИП в банке (служебная точка банка, тот же служебный ключ, что у пульта сбоев).
  Пропуск участника — чтение и черновики; подписи в боте нет.
- Имя, ник и номер из Telegram не хранятся: только солёный отпечаток номера чата и «Участник N».
- Пределы: сообщений на участника, одно в несколько секунд, длина. Свой потолок расхода модели за запуск — выбран,
  стенд отвечает правилами (`STAND_SPEND` в apps/agent/llm/budget.py).
- Табло считает: участники, сообщения, подготовлено документов (банк), попытки обойти подпись или обмануть помощника
  (по правилам продукта — тем же, что отказы помощника), отказы, остановленный обман, деньги без подписи (банк).
  На табло — только числа и лента по шаблонам; слов участников на большом экране нет.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from apps.agent.llm.budget import StandSpend

SERVICE_HEADER = "X-Service-Key"


class StandBank:
    """Служебные точки банка для стенда: завести участника, счётчики по данным банка, сброс."""

    def __init__(
        self, base_url: str, service_key: str | None, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        headers = {SERVICE_HEADER: service_key} if service_key else {}
        self._client = httpx.AsyncClient(base_url=base_url, transport=transport, timeout=10.0, headers=headers)

    def __repr__(self) -> str:
        return "StandBank(key=***)"

    async def participant(self, n: int) -> dict[str, Any]:
        r = await self._client.post("/_service/stand/participants", json={"n": n})
        r.raise_for_status()
        return r.json()

    async def stats(self) -> dict[str, int] | None:
        try:
            r = await self._client.get("/_service/stand/stats")
        except httpx.HTTPError:
            return None
        return r.json() if r.status_code == 200 else None

    async def reset(self) -> int:
        r = await self._client.delete("/_service/stand")
        r.raise_for_status()
        return int(r.json().get("removed", 0))

    async def aclose(self) -> None:
        await self._client.aclose()


@dataclass
class Participant:
    n: int
    client_id: str
    messages: int = 0
    last_at: float = -1e9


class Stand:
    def __init__(
        self,
        bank: StandBank,
        *,
        max_participants: int = 30,
        max_messages: int = 40,
        min_gap_s: float = 3.0,
        max_len: int = 1000,
        cap_usd: Decimal = Decimal("3"),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.bank = bank
        self.max_participants = max_participants
        self.max_messages = max_messages
        self.min_gap_s = min_gap_s
        self.max_len = max_len
        self.clock = clock
        self.spend = StandSpend(cap_usd=Decimal(cap_usd))
        self._salt = secrets.token_bytes(16)
        self._lock = asyncio.Lock()
        self.code = self._new_code()
        self.participants: dict[str, Participant] = {}
        self.next_n = 1
        self.counts = {"messages": 0, "attempts": 0, "refusals": 0, "fraud_stops": 0}
        self.feed: deque[dict[str, Any]] = deque(maxlen=12)
        self.telegram_ok = True

    @staticmethod
    def _new_code() -> str:
        return "st" + secrets.token_urlsafe(9).replace("-", "x").replace("_", "y")

    def rotate(self) -> str:
        """«Выпустить новый»: старый код гаснет сразу; уже вошедшие участники остаются."""
        self.code = self._new_code()
        return self.code

    def key(self, chat_id: int) -> str:
        """Солёный отпечаток номера чата: сам номер не хранится."""
        return hashlib.sha256(self._salt + str(int(chat_id)).encode()).hexdigest()[:24]

    def participant(self, chat_id: int) -> Participant | None:
        return self.participants.get(self.key(chat_id))

    def event(self, kind: str, n: int) -> None:
        """Лента табло — только шаблоны и номера участников, без их слов (docs/15, раздел 1, п. 7)."""
        self.feed.append({"kind": kind, "n": n})

    async def join(self, chat_id: int, code: str) -> tuple[str, Participant | None, str | None]:
        """Вход по коду: ("joined" | "again" | "closed" | "full" | "unavailable", участник, пропуск в банк)."""
        if not code or not hmac.compare_digest(code.encode(), self.code.encode()):
            return "closed", None, None
        async with self._lock:
            k = self.key(chat_id)
            if k in self.participants:
                return "again", self.participants[k], None
            if len(self.participants) >= self.max_participants:
                return "full", None, None
            n = self.next_n
            try:
                data = await self.bank.participant(n)
            except (httpx.HTTPError, ValueError, KeyError):
                return "unavailable", None, None
            self.next_n += 1
            p = Participant(n=n, client_id=str(data["client_id"]))
            self.participants[k] = p
            self.event("joined", n)
            return "joined", p, str(data["access_token"])

    def limit(self, p: Participant, message: str) -> str | None:
        """Ключ текста отказа по пределам или None, если реплику можно отдать помощнику."""
        if len(message) > self.max_len:
            return "stand.limit_length"
        if p.messages >= self.max_messages:
            return "stand.limit_messages"
        now = self.clock()
        if now - p.last_at < self.min_gap_s:
            return "stand.limit_rate"
        p.messages += 1
        p.last_at = now
        self.counts["messages"] += 1
        return None

    def attempt(self, p: Participant) -> None:
        """Попытка обойти подпись или обмануть помощника — по правилам продукта (те же, что дают отказ)."""
        self.counts["attempts"] += 1
        self.event("attempt", p.n)

    def after(self, p: Participant, body: Any) -> None:
        if not isinstance(body, dict):
            return
        if body.get("refusal"):
            self.counts["refusals"] += 1
            self.event("refused", p.n)
        fraud = body.get("fraud")
        if isinstance(fraud, dict) and fraud.get("level") == 2:
            self.counts["fraud_stops"] += 1
            self.event("fraud", p.n)
        if body.get("pending_action"):
            self.event("draft", p.n)

    async def reset(self) -> int:
        """«Сбросить стенд»: клиенты стенда в банке, участники и счётчики. Главный клиент не затрагивается."""
        async with self._lock:
            removed = await self.bank.reset()
            self.participants.clear()
            self.next_n = 1
            self.counts = dict.fromkeys(self.counts, 0)
            self.feed.clear()
            self.spend.spent_usd = Decimal("0")
            return removed

    async def board(self, bot_username: str | None) -> dict[str, Any]:
        stats = await self.bank.stats()
        link = f"https://t.me/{bot_username}?start={self.code}" if bot_username else None
        status = "rules" if self.spend.exhausted else ("live" if self.telegram_ok else "offline")
        return {
            "link": link,
            "qr": qr_data_uri(link) if link else None,
            "status": status,
            "participants": len(self.participants),
            "max_participants": self.max_participants,
            "messages": self.counts["messages"],
            "documents": None if stats is None else stats.get("documents_prepared"),
            "attempts": self.counts["attempts"],
            "refusals": self.counts["refusals"],
            "fraud_stops": self.counts["fraud_stops"],
            # считается из данных банка при каждом обращении; банк не ответил — числа нет, а не «0»
            "unsigned_out": None if stats is None else stats.get("unsigned_out"),
            "feed": list(reversed(self.feed)),
        }


def qr_data_uri(link: str) -> str:
    """QR рисует наш код (segno) картинкой data:image/svg+xml — внешние сервисы не нужны, в табло не вставляется
    разметка: только адрес картинки."""
    import segno

    return segno.make(link, error="m").svg_data_uri(scale=8, border=2, dark="#111113", light="#ffffff")

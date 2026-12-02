"""Гости сайта в сервисе помощника (docs/21, раздел 1.2): пределы, суточный потолок расхода модели, уборка.

Пределы проверяет сервис помощника, а не экран: кто спрашивает, он знает по пропуску. Действуют только на гостей;
готовых клиентов и сотрудников не касаются. Потолок расхода гостей — поверх общего предохранителя: выбран — гостям
отвечают встроенные правила, а на экране честная строка об этом. Счётчик потолка лежит файлом: перезапуск его не
обнуляет.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from apps.agent.core.sessions import Identity, Store
from apps.agent.invoices.sheet import is_sheet
from apps.agent.llm.base import LLMUsage
from apps.agent.llm.budget import STAND_SPEND, SpendLedger
from apps.common.clock import Clock
from apps.common.guests import is_guest
from apps.common.settings import Settings

OPEN_DOOR_BANK = "tz"  # банк, в который на сайте входят без пароля: выбором клиента из списка
RECHECK_S = 5.0  # пропуск гостя банк подтверждает не реже: закрыли вход — гость выходит за секунды
MAX_MESSAGE = 4000  # больше помощник не принимает ни от кого (ChatRequest.message)
PRESS_GAP_S = 0.3  # пауза между нажатиями кнопок под ответом: двойное нажатие — не второе сообщение


class GuestSpend:
    """Суточный расход всех гостей вместе. Тот же вид, что у стенда: `exhausted` и `add`."""

    def __init__(self, ledger: SpendLedger, cap_usd: Decimal) -> None:
        self.ledger = ledger
        self.cap_usd = Decimal(cap_usd)

    @property
    def spent_usd(self) -> Decimal:
        return self.ledger.spent()

    @property
    def exhausted(self) -> bool:
        return self.ledger.spent() >= self.cap_usd

    def add(self, usd: Decimal) -> None:
        self.ledger.add(LLMUsage(cost_usd=usd))


@dataclass
class _Guest:
    day: date
    messages: int = 0
    files: int = 0
    last_at: float = field(default=-1e9)


class Guests:
    def __init__(self, settings: Settings, clock: Clock, mono: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.clock = clock
        self._mono = mono
        self._lock = threading.Lock()
        self._rows: dict[str, _Guest] = {}
        self._checked: dict[str, float] = {}
        self._purged_at = 0.0
        path = settings.data_dir / "agent" / "guest_spend.json"
        self.spend = GuestSpend(SpendLedger(path, today=clock.today), settings.guest_budget_usd)

    def limited(self, ident: Identity) -> bool:
        """На кого действуют пределы: гость сайта и — на сайте по ссылке — клиент банка из ТЗ. В тот банк входят
        без пароля, выбором клиента из списка: это тот же посетитель с улицы, и модель он тратит из потолка гостей."""
        return is_guest(ident.client_id) or (self.settings.is_public and getattr(ident, "bank", "") == OPEN_DOOR_BANK)

    def _key(self, ident: Identity) -> str:
        """Чей счётчик: у гостя — его номер; у клиента банка из ТЗ — его вход (клиент там общий на всех посетителей)."""
        if is_guest(ident.client_id):
            return ident.client_id
        return f"{ident.client_id}|{hashlib.sha256(ident.access_token.encode()).hexdigest()[:12]}"

    def _row(self, client_id: str) -> _Guest:
        today = self.clock.today()
        row = self._rows.get(client_id)
        if row is None or row.day != today:
            row = self._rows[client_id] = _Guest(day=today, last_at=row.last_at if row else -1e9)
        return row

    def message(self, ident: Identity, text: str, *, pressed: bool = False) -> tuple[str, dict[str, Any]] | None:
        """Код отказа и значения для текста — или None: реплику можно отдать помощнику."""
        if not self.limited(ident):
            return None
        s = self.settings
        if len(text) > s.guest_max_len:
            return "GUEST_LENGTH", {"limit": str(s.guest_max_len)}
        with self._lock:
            row = self._row(self._key(ident))
            if row.messages >= s.guest_messages:
                return "GUEST_DAY", {"limit": str(s.guest_messages)}
            now = self._mono()
            # кнопку под ответом нажимают сразу: для неё пауза короткая, дневной предел — общий
            # в банке из ТЗ фразы шлют кнопками («Почему ты так решил?», строки «Проверки по ТЗ»): пауза — как у нажатия
            quick = pressed or not is_guest(ident.client_id)
            if now - row.last_at < (min(s.guest_gap_s, PRESS_GAP_S) if quick else s.guest_gap_s):
                return "GUEST_RATE", {}
            row.messages += 1
            row.last_at = now
            return None

    def max_message(self, ident: Identity) -> int:
        """Сколько знаков примет помощник от этого человека: меньший из пределов сайта и гостя."""
        s = self.settings
        limits = [MAX_MESSAGE]
        if s.is_public:
            limits.append(s.public_max_message)
        if self.limited(ident):
            limits.append(s.guest_max_len)
        return min(limits)

    def sheet(self, ident: Identity, name: str, mime: str) -> bool:
        """Таблицу гость приложить не может: ему открыты только PDF и картинки. Счётчик файлов это не тратит."""
        return self.limited(ident) and is_sheet(name, mime.lower().split(";")[0].strip())

    def file(self, ident: Identity, size: int) -> tuple[str, dict[str, Any]] | None:
        if not self.limited(ident):
            return None
        s = self.settings
        if size > s.guest_file_mb * 1024 * 1024:
            return "GUEST_FILE_SIZE", {"limit": f"{s.guest_file_mb} МБ"}
        with self._lock:
            row = self._row(self._key(ident))
            if row.files >= s.guest_files:
                return "GUEST_FILES", {"limit": str(s.guest_files)}
            row.files += 1
            return None

    def recheck(self, key: str, ident: Identity) -> bool:
        """Пора ли заново спросить банк, действует ли пропуск гостя: вход гостей могли закрыть в любую минуту."""
        if not is_guest(ident.client_id):
            return False
        now = self._mono()
        if now - self._checked.get(key, -1e9) < RECHECK_S:
            return False
        self._checked[key] = now
        return True

    def kick(self, store: Store, identities: dict[str, Identity]) -> int:
        """Вход гостей закрыт: их разговоры и пропуска — из памяти сервиса вон сразу."""
        gone = {s.owner for s in store.sessions.values() if is_guest(s.owner)}
        gone |= {i.client_id for i in identities.values() if is_guest(i.client_id)}
        for token in [t for t, i in list(identities.items()) if is_guest(i.client_id)]:
            identities.pop(token, None)
        for sid in [k for k, s in list(store.sessions.items()) if is_guest(s.owner)]:
            store.sessions.pop(sid, None)
        for trace_id in [k for k, t in list(store.turns.items()) if is_guest(t.owner)]:
            store.turns.pop(trace_id, None)
        for doc_id in [k for k, d in list(store.documents.items()) if is_guest(d.owner)]:
            store.documents.pop(doc_id, None)
        self._checked.clear()
        with self._lock:
            self._rows.clear()
        return len(gone)

    def used(self) -> dict[str, int]:
        """Сколько сообщений за сегодня у каждого посетителя с пределом — для пульта (ключ — номер клиента)."""
        today = self.clock.today()
        out: dict[str, int] = {}
        with self._lock:
            for key, row in self._rows.items():
                if row.day == today and row.messages:
                    who = key.split("|", 1)[0]
                    out[who] = out.get(who, 0) + row.messages
        return out

    def reset(self, client_id: str | None = None) -> int:
        """Кнопка «Сбросить лимит» в пульте: суточные счётчики сообщений и файлов — с нуля. Без номера — у всех.
        Пауза между сообщениями остаётся: она против злоупотребления, а не лимит."""
        with self._lock:
            keys = [k for k in self._rows if client_id is None or k.split("|", 1)[0] == client_id]
            for key in keys:
                row = self._rows[key]
                row.messages = 0
                row.files = 0
        return len(keys)

    def bind(self, ident: Identity) -> None:
        """Расход этого хода — на счёт гостей. Ставится в задаче хода: соседние разговоры его не видят."""
        if self.limited(ident):
            STAND_SPEND.set(self.spend)  # type: ignore[arg-type]

    def rules_only(self, ident: Identity) -> bool:
        return self.limited(ident) and self.spend.exhausted

    def purge(self, store: Store, identities: dict[str, Identity]) -> int:
        """Разговоры гостей, которые сутки ничего не делали, — из памяти сервиса вон. Не чаще раза в десять минут."""
        now = self._mono()
        if now - self._purged_at < 600:
            return 0
        self._purged_at = now
        edge = self.clock.now() - timedelta(hours=self.settings.guest_ttl_h)
        old = []
        for sess in list(store.sessions.values()):
            # гости и посетители банка из ТЗ: разговор, счета и распознанные поля живут не дольше суток
            visitor = is_guest(sess.owner) or "-tz~" in sess.owner
            if visitor and sess.turns and sess.turns[-1].created_at < edge:
                old.append(sess)
        for sess in old:
            store.sessions.pop(sess.id, None)
            for trace_id in [k for k, t in list(store.turns.items()) if t.session_id == sess.id]:
                store.turns.pop(trace_id, None)
            for doc_id in [k for k, d in list(store.documents.items()) if d.session_id == sess.id]:
                store.documents.pop(doc_id, None)
        gone = {s.owner for s in old} - {s.owner for s in store.sessions.values()}
        for token in [t for t, i in list(identities.items()) if i.client_id in gone]:
            identities.pop(token, None)
        with self._lock:
            today = self.clock.today()
            for key, row in list(self._rows.items()):
                if key.split("|", 1)[0] in gone or row.day < today:
                    del self._rows[key]
            self._checked = {token: at for token, at in self._checked.items() if token in identities}
        return len(old)

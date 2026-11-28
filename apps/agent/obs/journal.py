"""Журнал событий помощника (docs/05, раздел 4.5; BACKLOG 1.9).

Одна запись — одно событие `JournalEvent`. Записи идут в два места сразу: файл JSON Lines (для выгрузки
и разбора глазами) и таблицу SQLite (для вкладки «Журнал», поиска и статистики админ-панели).

Перед записью каждое событие проходит обезличивание: имена, УНП и счета заменяются метками. Код подписи и
пропуски в журнал не попадают никогда: поля с такими именами вырезаются целиком.
"""

from __future__ import annotations

import itertools
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from apps.agent.privacy.labeler import Labeler, scrub
from apps.common.bank import Channel
from apps.common.clock import Clock, SystemClock
from apps.common.journal import JournalEvent
from apps.common.settings import Settings

# Ключи, значения которых в журнал не пишутся ни в каком виде.
SECRET_KEYS = frozenset(
    {
        "code",
        "otp",
        "password",
        "token",
        "access_token",
        "sign_token",
        "phone_token",
        "authorization",
        "api_key",
        "secret",
    }
)
REDACTED = "[СКРЫТО]"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id   TEXT PRIMARY KEY,
    ts         TEXT NOT NULL,
    trace_id   TEXT NOT NULL,
    session_id TEXT NOT NULL,
    user       TEXT NOT NULL,
    turn       INTEGER NOT NULL,
    step       TEXT,
    actor      TEXT NOT NULL,
    event      TEXT NOT NULL,
    tool       TEXT,
    status     TEXT NOT NULL,
    error_code TEXT,
    model      TEXT,
    channel    TEXT NOT NULL,
    body       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_trace ON events(trace_id);
CREATE INDEX IF NOT EXISTS events_session ON events(session_id);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS events_event ON events(event);
"""

_counter = itertools.count()


def new_event_id() -> str:
    """Идентификатор, который сортируется по времени: ev_<наносекунды>_<счётчик>_<случайное>."""
    return f"ev_{time.time_ns():020d}_{next(_counter) % 1_000_000:06d}_{secrets.token_hex(2)}"


_UNP_LIKE = re.compile(r"(?<!\d)\d{9}(?!\d)")


def new_trace_id() -> str:
    """Номер запроса. Случайная строка не должна быть похожа на УНП (девять цифр подряд): иначе проверки
    «в журнале нет персональных данных» и обезличивание принимают номер запроса за УНП."""
    while True:
        value = "tr_" + secrets.token_hex(8)
        if not _UNP_LIKE.search(value):
            return value


def drop_secrets(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: (REDACTED if str(k).lower() in SECRET_KEYS else drop_secrets(v)) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [drop_secrets(v) for v in obj]
    return obj


class Journal:
    """Хранилище событий. `directory=None` — только в памяти (тесты)."""

    def __init__(self, directory: Path | None = None, clock: Clock | None = None) -> None:
        self.clock = clock or SystemClock()
        self.directory = directory
        self._lock = threading.Lock()
        self._listeners: list[Callable[[JournalEvent], None]] = []
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            self.jsonl_path: Path | None = directory / "journal.jsonl"
            db_target = str(directory / "journal.db")
        else:
            self.jsonl_path = None
            db_target = ":memory:"
        self._db = sqlite3.connect(db_target, check_same_thread=False)
        self._db.executescript(_SCHEMA)
        self._db.commit()

    @classmethod
    def for_settings(cls, settings: Settings, clock: Clock | None = None) -> Journal:
        """Журнал сервиса помощника: HW_DATA_DIR/agent/journal.jsonl и journal.db."""
        return cls(settings.service_data_dir("agent"), clock=clock)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def subscribe(self, listener: Callable[[JournalEvent], None]) -> None:
        """Подписка на новые события (поток SSE, счётчики админ-панели)."""
        self._listeners.append(listener)

    # --- запись ---------------------------------------------------------------------------------------

    def emit(self, labeler: Labeler | None = None, **fields: Any) -> JournalEvent:
        """Записать событие. Поля `input` и `result_brief` обезличиваются, секреты вырезаются."""
        raw_input = fields.pop("input", None)
        raw_brief = fields.pop("result_brief", None)
        safe_input = scrub(drop_secrets(raw_input), labeler) if raw_input is not None else None
        safe_brief = scrub(str(raw_brief), labeler) if raw_brief is not None else None
        event = JournalEvent(
            event_id=fields.pop("event_id", None) or new_event_id(),
            ts=fields.pop("ts", None) or self.clock.now(),
            input=safe_input,
            result_brief=safe_brief,
            **fields,
        )
        self.write(event)
        return event

    def write(self, event: JournalEvent) -> None:
        body = event.model_dump_json()
        with self._lock:
            if self.jsonl_path is not None:
                with self.jsonl_path.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(body + "\n")
            self._db.execute(
                "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event.event_id,
                    event.ts.isoformat(),
                    event.trace_id,
                    event.session_id,
                    event.user,
                    event.turn,
                    event.step,
                    event.actor,
                    event.event,
                    event.tool,
                    event.status,
                    event.error_code,
                    event.model,
                    event.channel,
                    body,
                ),
            )
            self._db.commit()
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001, S112 — подписчик не должен ронять запись журнала
                continue

    # --- чтение ---------------------------------------------------------------------------------------

    def _query(self, sql: str, args: tuple[Any, ...]) -> list[JournalEvent]:
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [JournalEvent.model_validate_json(row[0]) for row in rows]

    def by_trace(self, trace_id: str) -> list[JournalEvent]:
        return self._query("SELECT body FROM events WHERE trace_id=? ORDER BY event_id", (trace_id,))

    def by_session(self, session_id: str, limit: int = 1000) -> list[JournalEvent]:
        return self._query("SELECT body FROM events WHERE session_id=? ORDER BY event_id LIMIT ?", (session_id, limit))

    def get(self, event_id: str) -> JournalEvent | None:
        found = self._query("SELECT body FROM events WHERE event_id=?", (event_id,))
        return found[0] if found else None

    def search(
        self,
        *,
        event: str | None = None,
        user: str | None = None,
        error_code: str | None = None,
        status: str | None = None,
        since: str | None = None,
        limit: int = 200,
    ) -> list[JournalEvent]:
        """Поиск для админ-панели. Условия только равенством, значения — параметрами SQL."""
        where: list[str] = []
        args: list[Any] = []
        for column, value in (("event", event), ("user", user), ("error_code", error_code), ("status", status)):
            if value is not None:
                where.append(f"{column}=?")
                args.append(value)
        if since is not None:
            where.append("ts>=?")
            args.append(since)
        sql = "SELECT body FROM events"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY event_id DESC LIMIT ?"
        args.append(limit)
        return self._query(sql, tuple(args))

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM events").fetchone()[0])

    def export_jsonl(self, trace_id: str | None = None) -> Iterator[str]:
        events = self.by_trace(trace_id) if trace_id else self._query("SELECT body FROM events ORDER BY event_id", ())
        for ev in events:
            yield ev.model_dump_json() + "\n"


class TraceLog:
    """Журнал, привязанный к одному запросу: trace_id, сессия, пользователь, ход, канал и метки сессии."""

    def __init__(
        self,
        journal: Journal,
        *,
        trace_id: str,
        session_id: str,
        user: str,
        turn: int,
        channel: Channel = "web",
        labeler: Labeler | None = None,
    ) -> None:
        self.journal = journal
        self.trace_id = trace_id
        self.session_id = session_id
        self.user = user
        self.turn = turn
        self.channel = channel
        self.labeler = labeler

    def emit(self, event: str, actor: str, **fields: Any) -> JournalEvent:
        return self.journal.emit(
            labeler=self.labeler,
            trace_id=self.trace_id,
            session_id=self.session_id,
            user=self.user,
            turn=self.turn,
            channel=self.channel,
            event=event,
            actor=actor,
            **fields,
        )

    def events(self) -> list[JournalEvent]:
        return self.journal.by_trace(self.trace_id)

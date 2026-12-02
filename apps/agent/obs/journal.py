"""Журнал событий помощника (docs/05, раздел 4.5; BACKLOG 1.9).

Одна запись — одно событие `JournalEvent`. Записи идут в два места сразу: файл JSON Lines (для выгрузки
и разбора глазами) и таблицу SQLite (для вкладки «Журнал», поиска и статистики админ-панели).

Перед записью каждое событие проходит обезличивание: имена, УНП и счета заменяются метками. Код подписи и
пропуски в журнал не попадают никогда: поля с такими именами вырезаются целиком.
"""

from __future__ import annotations

import itertools
import json
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from apps.agent.obs.integrity import (
    ANCHOR_EVERY,
    ANCHOR_SECONDS,
    Anchor,
    IntegrityReport,
    anchor_from,
    chain_hash,
    verify_rows,
)
from apps.agent.privacy.labeler import Labeler, scrub
from apps.common import crypto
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
# цепочка отпечатков (docs/15, раздел 3): колонки добавляются к старой базе при обновлении
_CHAIN_COLUMNS = (("seq", "INTEGER"), ("hash", "TEXT"))
_LAST = "SELECT seq, hash FROM events WHERE seq IS NOT NULL ORDER BY seq DESC LIMIT 1"

_counter = itertools.count()
# выборки пульта читают тело записи (json_extract(body, …), SELECT body): оно зашифровано — его открывает функция dec()
_BODY_IN_SQL = re.compile(r"(?<![\w.])((?:\w+\.)?body)(?!\w)")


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

    def __init__(
        self,
        directory: Path | None = None,
        clock: Clock | None = None,
        anchor_dir: Path | None = None,
        box: crypto.Box | None = None,
    ) -> None:
        self.clock = clock or SystemClock()
        # содержимое записей зашифровано при хранении (AES-256-GCM): и в базе, и в файле JSON Lines
        self.box = box or crypto.box()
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
        if directory is not None:
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.create_function("dec", 1, self.box.open, deterministic=True)
        self._db.executescript(_SCHEMA)
        have = {row[1] for row in self._db.execute("PRAGMA table_info(events)").fetchall()}
        for column, kind in _CHAIN_COLUMNS:
            if column not in have:
                self._db.execute(f"ALTER TABLE events ADD COLUMN {column} {kind}")  # noqa: S608 — имена из кода
        self._db.execute("CREATE INDEX IF NOT EXISTS events_seq ON events(seq)")
        self._db.commit()
        # якорь: файл вне журнала (data/anchors/) и запись в сервисе банка (другая база); в тестах — в памяти
        self.anchor_dir = anchor_dir
        self.anchor_sink: Callable[[dict[str, Any]], None] | None = None  # запись якоря в банк
        self.anchor_source: Callable[[], dict[str, Any] | None] | None = None  # чтение якоря из банка
        self._mem_anchor: dict[str, Any] | None = None
        self._last_anchor_at = 0.0
        self._backup: tuple[str, int | None, str | None, str] | None = None  # для «Вернуть как было» на пульте
        self._chain_old_rows()
        row = self._db.execute(_LAST).fetchone()
        self._last_seq: int = int(row[0]) if row else 0
        self._last_hash: str | None = row[1] if row else None

    @classmethod
    def for_settings(cls, settings: Settings, clock: Clock | None = None) -> Journal:
        """Журнал сервиса помощника: HW_DATA_DIR/agent/journal.jsonl и journal.db; якоря — HW_DATA_DIR/anchors/."""
        return cls(
            settings.service_data_dir("agent"),
            clock=clock,
            anchor_dir=settings.service_data_dir("anchors"),
            box=crypto.box(settings),
        )

    def _chain_old_rows(self) -> None:
        """Записи, сделанные до цепочки, получают номер и отпечаток один раз — по порядку записи."""
        rows = self._db.execute("SELECT rowid, body FROM events WHERE seq IS NULL ORDER BY rowid").fetchall()
        if not rows:
            return
        last = self._db.execute(_LAST).fetchone()
        seq, prev = (int(last[0]), last[1]) if last else (0, None)
        for rowid, body in rows:
            seq += 1
            record = json.loads(self.box.open(body))
            record["seq"], record["prev_hash"] = seq, prev
            record.pop("hash", None)
            record["hash"] = chain_hash(prev, record)
            prev = record["hash"]
            self._db.execute(
                "UPDATE events SET seq=?, hash=?, body=? WHERE rowid=?",
                (seq, prev, self.box.seal(json.dumps(record, ensure_ascii=False)), rowid),
            )
        self._db.commit()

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
        return self.write(event)

    def write(self, event: JournalEvent) -> JournalEvent:
        anchor_due = False
        with self._lock:
            seq = self._last_seq + 1
            record = event.model_dump(mode="json")
            record["seq"], record["prev_hash"] = seq, self._last_hash
            record.pop("hash", None)
            own = chain_hash(self._last_hash, record)
            event = event.model_copy(update={"seq": seq, "prev_hash": self._last_hash, "hash": own})
            record["hash"] = own
            plain = json.dumps(record, ensure_ascii=False)
            body = self.box.seal(plain)
            if self.jsonl_path is not None:
                with self.jsonl_path.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(self.box.seal(plain) + "\n")
            self._db.execute(
                "INSERT INTO events (event_id, ts, trace_id, session_id, user, turn, step, actor, event, tool, status, "
                "error_code, model, channel, body, seq, hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                    seq,
                    own,
                ),
            )
            self._db.commit()
            self._last_seq, self._last_hash = seq, own
            anchor_due = seq % ANCHOR_EVERY == 0 or time.monotonic() - self._last_anchor_at > ANCHOR_SECONDS
        if anchor_due:
            self.anchor()
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001, S112 — подписчик не должен ронять запись журнала
                continue
        return event

    # --- целостность (docs/15, раздел 3) ------------------------------------------------------------

    def anchor(self) -> Anchor | None:
        """Якорь: последний отпечаток, число записей и время — в файл вне журнала и в сервис банка."""
        with self._lock:
            if not self._last_seq or self._last_hash is None:
                return None
            count = int(self._db.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            data = {"seq": self._last_seq, "hash": self._last_hash, "count": count, "at": self.clock.now().isoformat()}
            self._last_anchor_at = time.monotonic()
            if self.anchor_dir is not None:
                self.anchor_dir.mkdir(parents=True, exist_ok=True)
                with (self.anchor_dir / "journal-anchors.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(data, ensure_ascii=False) + "\n")
            else:
                self._mem_anchor = data
        if self.anchor_sink is not None:
            try:
                self.anchor_sink(data)
            except Exception:  # noqa: BLE001, S110 — банк недоступен: якорь в файле всё равно есть
                pass
        return anchor_from(data, "file")

    def anchors(self) -> list[Anchor]:
        """Последний якорь из файла и из банка — то, с чем сверяется журнал."""
        out: list[Anchor] = []
        data: dict[str, Any] | None = self._mem_anchor
        if self.anchor_dir is not None:
            path = self.anchor_dir / "journal-anchors.jsonl"
            if path.exists():
                lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
                data = json.loads(lines[-1]) if lines else None
        if data:
            found = anchor_from(data, "file")
            if found:
                out.append(found)
        if self.anchor_source is not None:
            try:
                bank = self.anchor_source()
            except Exception:  # noqa: BLE001 — банк молчит: сверяемся с файлом
                bank = None
            found = anchor_from(bank or {}, "bank")
            if found:
                out.append(found)
        return out

    def _rows(self, page: int = 500) -> Iterator[tuple[int, str]]:
        """Записи по порядку номеров, страницами: ни замок, ни память не заняты на всю проверку."""
        seq, rowid = 0, 0
        while True:
            with self._lock:
                got = self._db.execute(
                    "SELECT seq, rowid, body FROM events WHERE seq IS NOT NULL "
                    "AND (seq > ? OR (seq = ? AND rowid > ?)) ORDER BY seq, rowid LIMIT ?",
                    (seq, seq, rowid, page),
                ).fetchall()
            for s, r, body in got:
                yield int(s), self.box.open(body)
                seq, rowid = int(s), int(r)
            if len(got) < page:
                return

    def verify(self, *, set_anchor: bool = True) -> IntegrityReport:
        """Пройти всю цепочку и сверить её с якорями. Цела — поставить новый якорь (проверка — тоже повод)."""
        started = time.perf_counter()
        anchors = self.anchors()
        with self._lock:
            total = int(self._db.execute("SELECT COUNT(*) FROM events WHERE seq IS NOT NULL").fetchone()[0])
        report = verify_rows(self._rows(), anchors, total)
        report.duration_ms = int((time.perf_counter() - started) * 1000)
        if report.ok and set_anchor:
            fresh = self.anchor()
            report.anchor = fresh or report.anchor
        return report

    # --- для показа: правка в обход сервиса (пульт сбоев, docs/15, 3.5) -------------------------------

    def tamper(self, action: str) -> int | None:
        """«Подправить запись задним числом» или «Удалить запись»: база меняется напрямую, мимо записи журнала.
        Берётся запись из середины журнала; копия хранится для «Вернуть как было»."""
        with self._lock:
            self._restore_locked()
            total = self._last_seq
            if total < 3:
                return None
            target = max(1, total // 2)
            row = self._db.execute("SELECT event_id, seq, hash, body FROM events WHERE seq=?", (target,)).fetchone()
            if row is None:
                return None
            self._backup = (row[0], row[1], row[2], row[3])
            if action == "delete":
                self._db.execute("DELETE FROM events WHERE event_id=?", (row[0],))
            else:
                record = json.loads(self.box.open(row[3]))
                record["result_brief"] = (record.get("result_brief") or "") + " (исправлено задним числом)"
                body = self.box.seal(json.dumps(record, ensure_ascii=False))
                self._db.execute("UPDATE events SET body=? WHERE event_id=?", (body, row[0]))
            self._db.commit()
            return target

    def restore(self) -> bool:
        with self._lock:
            done = self._restore_locked()
            self._db.commit()
            return done

    def _restore_locked(self) -> bool:
        if self._backup is None:
            return False
        event_id, seq, own, body = self._backup
        record = JournalEvent.model_validate_json(self.box.open(body))
        self._db.execute("DELETE FROM events WHERE event_id=?", (event_id,))
        self._db.execute(
            "INSERT INTO events (event_id, ts, trace_id, session_id, user, turn, step, actor, event, tool, status, "
            "error_code, model, channel, body, seq, hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (record.event_id, record.ts.isoformat(), record.trace_id, record.session_id, record.user, record.turn,
             record.step, record.actor, record.event, record.tool, record.status, record.error_code, record.model,
             record.channel, body, seq, own),
        )  # fmt: skip
        self._backup = None
        return True

    # --- чтение ---------------------------------------------------------------------------------------

    def ordered(self) -> list[JournalEvent]:
        """Весь журнал по номерам записей — для выгрузки с отпечатками."""
        return self._query("SELECT body FROM events ORDER BY seq", ())

    def _query(self, sql: str, args: tuple[Any, ...]) -> list[JournalEvent]:
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [JournalEvent.model_validate_json(self.box.open(row[0])) for row in rows]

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

    def select(self, sql: str, args: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        """Выборка для статистики пульта банка — только чтение: ничего, кроме SELECT и WITH, не выполняется."""
        if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
            raise ValueError("только чтение журнала")
        sql = _BODY_IN_SQL.sub(r"dec(\1)", sql)
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def export_jsonl(self, trace_id: str | None = None) -> Iterator[str]:
        events = self.by_trace(trace_id) if trace_id else self.ordered()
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

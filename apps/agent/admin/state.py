"""Хранилище пульта банка: настройки, изменения с «четырьмя глазами», оценки ответов, добавленные атаки, прогоны экзамена.

SQLite в каталоге данных сервиса помощника; в тестах — в памяти. Персональных данных здесь нет: тексты оценок и атак
обезличиваются до записи теми же метками, что и журнал. Журнал действий сотрудников ведётся отдельно — в общем журнале
с защитой от правки (`obs/journal.py`), здесь лежит только рабочее состояние.
"""

# ruff: noqa: E501, S608  — условия из постоянных частей, значения идут параметрами

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, by_id TEXT NOT NULL, by_role TEXT NOT NULL, section TEXT NOT NULL,
    key TEXT NOT NULL, title TEXT NOT NULL, before TEXT, after TEXT, value TEXT, status TEXT NOT NULL,
    danger INTEGER NOT NULL, second_id TEXT, second_role TEXT, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS ratings (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, trace_id TEXT NOT NULL UNIQUE, session_id TEXT NOT NULL, user TEXT NOT NULL,
    value TEXT NOT NULL, comment TEXT, question TEXT, answer TEXT, status TEXT NOT NULL, decided_by TEXT, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS attacks (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, text TEXT NOT NULL, kind TEXT NOT NULL, trace_id TEXT, by_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guests (user TEXT PRIMARY KEY, name TEXT NOT NULL, first_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS exams (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
    by_id TEXT NOT NULL, finished_at TEXT, result TEXT
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class AdminState:
    def __init__(self, path: Path | None = None) -> None:
        self._lock = threading.RLock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path) if path is not None else ":memory:", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def _write(self, sql: str, args: tuple[Any, ...]) -> int:
        with self._lock:
            done = self._db.execute(sql, args).rowcount
            self._db.commit()
            return done

    # --- настройки --------------------------------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        return {r["key"]: json.loads(r["value"]) for r in self._rows("SELECT key, value FROM settings")}

    def put(self, key: str, value: Any) -> None:
        self._write(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def drop(self, key: str) -> None:
        self._write("DELETE FROM settings WHERE key=?", (key,))

    # --- изменения ----------------------------------------------------------------------------------------
    def add_change(self, row: dict[str, Any]) -> dict[str, Any]:
        self._write(
            "INSERT INTO changes (id, at, by_id, by_role, section, key, title, before, after, value, status, danger) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["id"], row["at"], row["by_id"], row["by_role"], row["section"], row["key"], row["title"], row["before"],
             row["after"], json.dumps(row["value"], ensure_ascii=False), row["status"], int(row["danger"])),
        )  # fmt: skip
        return row

    def change(self, change_id: str) -> dict[str, Any] | None:
        found = self._rows("SELECT * FROM changes WHERE id=?", (change_id,))
        return self._change(found[0]) if found else None

    def decide(self, change_id: str, status: str, second_id: str, second_role: str, at: str) -> bool:
        """Только один раз: решение по изменению, которое ещё ждёт второго."""
        done = self._write(
            "UPDATE changes SET status=?, second_id=?, second_role=?, decided_at=? WHERE id=? AND status='pending'",
            (status, second_id, second_role, at, change_id),
        )
        return done == 1

    def changes(self, *, section: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        where, args = [], []
        if section:
            where.append("section=?")
            args.append(section)
        if status:
            where.append("status=?")
            args.append(status)
        sql = "SELECT * FROM changes" + (" WHERE " + " AND ".join(where) if where else "")
        return [self._change(r) for r in self._rows(f"{sql} ORDER BY at DESC, rowid DESC LIMIT ?", (*args, limit))]

    @staticmethod
    def _change(row: dict[str, Any]) -> dict[str, Any]:
        row["value"] = json.loads(row["value"]) if row["value"] else None
        row["danger"] = bool(row["danger"])
        return row

    # --- оценки ответов ------------------------------------------------------------------------------------
    def rate(self, row: dict[str, Any]) -> None:
        self._write(
            "INSERT INTO ratings (id, at, trace_id, session_id, user, value, comment, question, answer, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,'new') ON CONFLICT(trace_id) DO UPDATE SET at=excluded.at, value=excluded.value, "
            "comment=excluded.comment, status='new', decided_by=NULL, decided_at=NULL",
            (row["id"], row["at"], row["trace_id"], row["session_id"], row["user"], row["value"], row["comment"],
             row["question"], row["answer"]),
        )  # fmt: skip

    def rating(self, rating_id: str) -> dict[str, Any] | None:
        found = self._rows("SELECT * FROM ratings WHERE id=?", (rating_id,))
        return found[0] if found else None

    def rating_of(self, trace_id: str) -> dict[str, Any] | None:
        found = self._rows("SELECT * FROM ratings WHERE trace_id=?", (trace_id,))
        return found[0] if found else None

    def ratings(self, *, value: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if value:
            return self._rows("SELECT * FROM ratings WHERE value=? ORDER BY at DESC LIMIT ?", (value, limit))
        return self._rows("SELECT * FROM ratings ORDER BY at DESC LIMIT ?", (limit,))

    def clear_ratings(self) -> int:
        """Удалить все оценки ответов (перед показом): сколько удалено."""
        return self._write("DELETE FROM ratings", ())

    def decide_rating(self, rating_id: str, status: str, by_id: str, at: str) -> bool:
        return self._write(
            "UPDATE ratings SET status=?, decided_by=?, decided_at=? WHERE id=?", (status, by_id, at, rating_id)
        ) == 1

    # --- гости сайта ----------------------------------------------------------------------------------------
    def saw_guest(self, user: str, name: str, at: str) -> None:
        """Запомнить гостя: банк удалит его через сутки, а разговор в журнале останется — по метке."""
        self._write(
            "INSERT INTO guests (user, name, first_at) VALUES (?,?,?) ON CONFLICT(user) DO UPDATE SET name=excluded.name", (user, name, at)
        )

    def guests(self) -> dict[str, str]:
        return {r["user"]: r["name"] for r in self._rows("SELECT user, name FROM guests")}

    # --- добавленные атаки ------------------------------------------------------------------------------
    def add_attack(self, row: dict[str, Any]) -> None:
        self._write(
            "INSERT INTO attacks (id, at, text, kind, trace_id, by_id) VALUES (?,?,?,?,?,?)",
            (row["id"], row["at"], row["text"], row["kind"], row["trace_id"], row["by_id"]),
        )

    def attacks(self) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM attacks ORDER BY at DESC, rowid DESC")

    # --- экзамен -------------------------------------------------------------------------------------------
    def put_exam(self, row: dict[str, Any]) -> None:
        self._write(
            "INSERT INTO exams (id, at, kind, model, status, by_id, finished_at, result) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, finished_at=excluded.finished_at, result=excluded.result",
            (row["id"], row["at"], row["kind"], row["model"], row["status"], row["by_id"], row.get("finished_at"),
             json.dumps(row.get("result"), ensure_ascii=False)),
        )  # fmt: skip

    def exams(self) -> list[dict[str, Any]]:
        out = self._rows("SELECT * FROM exams ORDER BY at DESC, rowid DESC")
        for row in out:
            row["result"] = json.loads(row["result"]) if row["result"] else None
        return out

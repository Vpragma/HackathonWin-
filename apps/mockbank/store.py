"""Хранилище банка А: SQLite в одном файле, объекты — JSON по видам.

Банк держит рабочее состояние в памяти процесса и пишет каждое изменение в файл сразу (write-through).
Перезапуск сервиса поднимает состояние из файла; сброс пересоздаёт файл из генератора.

Объекты (документы, получатели, счета, гостевые копии) лежат в файле зашифрованными — AES-256-GCM, `apps/common/crypto.py`.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from pathlib import Path

from apps.common import crypto

# 2 — история 14 месяцев, коды MCC, кредит, каталог карт (29.11.2026)
# 3 — банк Б со своим клиентом и правилами, готовые клиенты банка А (30.11.2026): прежняя база заменяется исходной
SCHEMA_VERSION = "3"


class Store:
    def __init__(self, path: Path | str, box: crypto.Box | None = None) -> None:
        self.path = str(path)
        self.box = box or crypto.box()
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self.conn.execute("CREATE TABLE IF NOT EXISTS objects (kind TEXT, id TEXT, data TEXT, PRIMARY KEY(kind, id))")
        self.conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def meta(self) -> dict[str, str]:
        with self._lock:
            return dict(self.conn.execute("SELECT key, value FROM meta").fetchall())

    def is_ready(self) -> bool:
        return self.meta().get("schema") == SCHEMA_VERSION

    def load(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        with self._lock:
            for kind, data in self.conn.execute("SELECT kind, data FROM objects ORDER BY rowid"):
                out.setdefault(kind, []).append(self.box.open(data))
        return out

    def replace_all(self, rows: Iterable[tuple[str, str, str]], meta: dict[str, str]) -> None:
        with self._lock:
            cur = self.conn.cursor()
            keep = "('journal_anchor', 'guest_last', 'guests_open')"
            kept = cur.execute(f"SELECT key, value FROM meta WHERE key IN {keep}").fetchall()  # noqa: S608 — из кода
            # якорь журнала помощника, последний номер гостя и выключатель гостей — не данные демо: сброс их не стирает
            meta = {**dict(kept), **meta}
            cur.execute("BEGIN")
            try:
                cur.execute("DELETE FROM objects")
                cur.execute("DELETE FROM meta")
                cur.executemany("INSERT INTO objects (kind, id, data) VALUES (?, ?, ?)", self._sealed(rows))
                cur.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", list(meta.items()))
                cur.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema', ?)", (SCHEMA_VERSION,))
                cur.execute("COMMIT")
            except Exception:
                cur.execute("ROLLBACK")
                raise

    def save_many(self, rows: Iterable[tuple[str, str, str]]) -> None:
        rows = self._sealed(rows)
        if not rows:
            return
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.executemany("INSERT OR REPLACE INTO objects (kind, id, data) VALUES (?, ?, ?)", rows)
                cur.execute("COMMIT")
            except Exception:
                cur.execute("ROLLBACK")
                raise

    def _sealed(self, rows: Iterable[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
        return [(kind, obj_id, self.box.seal(data)) for kind, obj_id, data in rows]

    def delete(self, kind: str, obj_id: str) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM objects WHERE kind = ? AND id = ?", (kind, obj_id))

    def delete_many(self, rows: Iterable[tuple[str, str]]) -> None:
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.executemany("DELETE FROM objects WHERE kind = ? AND id = ?", list(rows))
                cur.execute("COMMIT")
            except Exception:
                cur.execute("ROLLBACK")
                raise

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

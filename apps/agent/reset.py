"""Сброс помощника перед показом: журнал и диалоги — к исходному виду, учёт расхода на модель — остаётся.

Вызывает `scripts/reset_demo.py`, когда помощник не запущен: `reset(data_dir)`, где data_dir = HW_DATA_DIR/agent.
Диалоги, реплики и проверки черновиков живут в памяти процесса и исчезают при его остановке; на диске —
только журнал (journal.jsonl и journal.db) и суточный расход на модель (llm_spend.json).
"""

from __future__ import annotations

from pathlib import Path

JOURNAL_FILES = ("journal.jsonl", "journal.db", "journal.db-journal", "journal.db-wal", "journal.db-shm")
KEEP = ("llm_spend.json",)


def reset(data_dir: Path) -> str:
    data_dir = Path(data_dir)
    removed = []
    for name in JOURNAL_FILES:
        path = data_dir / name
        if path.is_file():
            path.unlink()
            removed.append(name)
    kept = [name for name in KEEP if (data_dir / name).exists()]
    parts = ["журнал очищен" if removed else "журнал уже пуст", "диалоги начнутся заново"]
    if kept:
        parts.append("учёт расхода на модель сохранён")
    return ", ".join(parts)

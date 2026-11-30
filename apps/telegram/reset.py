"""Сброс перед показом: что уже присылали, счёт за сутки и настройка «что присылать» — к началу.

Вызывает `scripts/reset_demo.py`, как и сброс других сервисов: `reset(data_dir)`, где data_dir = HW_DATA_DIR/telegram.
Без этого репетиция «съела» бы показ: о том же документе второй раз не пишут, а «Не присылать» остаётся в силе.
Привязки чатов и пропуска живут только в памяти сервиса и исчезают при его остановке.
"""

from __future__ import annotations

from pathlib import Path

from apps.telegram.notify import DB_NAME, NotifyStore


def reset(data_dir: Path) -> str:
    path = Path(data_dir) / DB_NAME
    if not path.is_file():
        return "помощник первым ещё не писал"
    store = NotifyStore(path)
    try:
        store.forget_all()
    finally:
        store.close()
    return "что уже присылали и настройка «что присылать» — к началу"

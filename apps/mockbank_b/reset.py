"""Сброс банка Б к исходным данным без запущенного сервиса.

    python -m apps.mockbank_b.reset                      # данные — в HW_DATA_DIR/mockbank-b/
    python -m apps.mockbank_b.reset --today 2026-12-01   # день сброса задан явно

Работающий банк сбрасывается иначе: POST /_service/reset.
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from apps.common import crypto
from apps.common.clock import FixedClock, SystemClock
from apps.common.money import format_date
from apps.common.settings import get_settings
from apps.mockbank.core import BankCore
from apps.mockbank.store import Store
from apps.mockbank_b.app import DATA_NAME, DB_NAME, VARIANT


def reset(data_dir: Path, today: date | None = None) -> str:
    """Пересоздать базу банка Б в `data_dir`. Вернуть строку «что сделано» для scripts/reset_demo.py."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    clock = FixedClock(f"{today.isoformat()}T09:00:00+03:00") if today else SystemClock()
    store = Store(data_dir / DB_NAME, box=crypto.box(get_settings()))
    try:
        core = BankCore(store, clock, bank_name=get_settings().bank_b_name, variant=VARIANT)
        data = core.reset(today)
    finally:
        store.close()
    return (
        f"Банк Б: исходные данные на {format_date(data.today)} — клиентов {len(data.clients)}, "
        f"документов {len(data.documents)}, строк выписки {len(data.transactions)}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Сброс банка Б к исходным данным")
    parser.add_argument("--data-dir", type=Path, default=None, help="каталог данных банка")
    parser.add_argument("--today", type=date.fromisoformat, default=None, help="день сброса, ГГГГ-ММ-ДД")
    args = parser.parse_args()
    data_dir = args.data_dir or get_settings().service_data_dir(DATA_NAME)
    print(reset(data_dir, args.today))


if __name__ == "__main__":
    main()

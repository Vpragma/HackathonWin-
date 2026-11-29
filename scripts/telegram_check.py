"""Проверка бота Telegram (work/HUMAN.md, 23:45): токен из .env читает код продукта, сам токен не печатается.

Один вызов getMe — сообщения не забираются и никому ничего не отправляется. Ответ одной строкой:
«рабочий: @имя_бота», «не рабочий» или «ключа нет».

    py scripts/telegram_check.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apps.common.settings import get_settings  # noqa: E402
from apps.telegram.bot import TelegramApi  # noqa: E402


async def check() -> str:
    token = get_settings().telegram_token
    if token is None or not token.get_secret_value():
        return "ключа нет"
    api = TelegramApi(token.get_secret_value())
    try:
        me = await api.get_me()
    except Exception:  # noqa: BLE001 — сеть, неверный токен: подробности не печатаем
        return "не рабочий"
    finally:
        await api.aclose()
    return f"рабочий: @{me.get('username', '?')}"


if __name__ == "__main__":
    print(asyncio.run(check()))

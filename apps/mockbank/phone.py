"""Отправка кода подписи на привязанный телефон — в чат Telegram (docs/15, раздел 2). Отправляет банк, как SMS.

Токен бота живёт только в адресе Telegram API; журнал httpx приглушён, ошибки описываются названием типа.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import httpx

log = logging.getLogger("apps.mockbank.phone")
logging.getLogger("httpx").setLevel(logging.WARNING)  # иначе адрес с токеном уйдёт в журнал
logging.getLogger("httpcore").setLevel(logging.WARNING)


def telegram_sender(token: str, transport: httpx.BaseTransport | None = None) -> Callable[[int, str], bool]:
    """Функция «чат, текст → доставлено ли». Не доставлено — банк кладёт код в окно «телефон», как раньше."""
    client = httpx.Client(base_url=f"https://api.telegram.org/bot{token}/", transport=transport,
                          timeout=httpx.Timeout(8.0, connect=4.0))  # fmt: skip

    def send(chat_id: int, message: str) -> bool:
        try:
            resp = client.post("sendMessage", json={"chat_id": int(chat_id), "text": message,
                                                    "disable_web_page_preview": True})  # fmt: skip
            return resp.status_code == 200 and bool(resp.json().get("ok"))
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("телефон: код не доставлен в Telegram (%s)", type(exc).__name__)
            return False

    return send

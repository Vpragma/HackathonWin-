"""Вход по паролю: сравнение без утечки времени и пауза после пяти неверных попыток подряд (docs/21, раздел 1.1).

Пароли — из окружения сервера; здесь их нет ни в коде, ни в журнале, ни в ответах. Счётчик — в памяти процесса: по паре
«логин и адрес» и отдельно по логину со всех адресов, чтобы перебор с разных адресов тоже упирался в паузу.
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

ATTEMPTS = 5
PAUSE_S = 60
TOTAL_ATTEMPTS = 40  # неверных подряд по одному логину со всех адресов
TOTAL_PAUSE_S = 300
KEYS_MAX = 5000


def same(given: str, secret: str | None) -> bool:
    """Совпал ли пароль. Нет пароля в настройках — не совпал никакой."""
    left = hashlib.sha256(given.encode("utf-8")).digest()
    right = hashlib.sha256((secret or "").encode("utf-8")).digest()
    return hmac.compare_digest(left, right) and bool(secret)


@dataclass
class _Row:
    failed: int = 0
    until: float = 0.0


class Gate:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._rows: dict[tuple[str, str], _Row] = {}

    def wait_s(self, login: str, addr: str) -> int:
        """Сколько секунд ещё ждать этому логину с этого адреса; 0 — можно пробовать."""
        with self._lock:
            now = self._clock()
            until = max((self._rows[k].until for k in ((login, addr), (login, "*")) if k in self._rows), default=0.0)
            return max(0, int(until - now + 0.999))

    def failed(self, login: str, addr: str) -> None:
        with self._lock:
            now = self._clock()
            if len(self._rows) > KEYS_MAX:
                self._rows = {k: r for k, r in self._rows.items() if r.until > now or k[1] == "*"}
            for key, limit, pause in (
                ((login, addr), ATTEMPTS, PAUSE_S),
                ((login, "*"), TOTAL_ATTEMPTS, TOTAL_PAUSE_S),
            ):
                row = self._rows.setdefault(key, _Row())
                row.failed += 1
                if row.failed >= limit:
                    row.failed = 0
                    row.until = now + pause

    def passed(self, login: str, addr: str) -> None:
        with self._lock:
            self._rows.pop((login, addr), None)
            self._rows.pop((login, "*"), None)


# Адрес посетителя сообщает сервер сайта (scripts/serve.py) этим заголовком; присланный из браузера он отбрасывает.
ADDR_HEADER = "X-Client-Addr"

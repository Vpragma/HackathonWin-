"""Пропуск банка из ТЗ — JWT с подписью HS256 (в описании API: «Аутентификация: JWT»).

Внутри: `sub` — номер клиента, `uid` — номер пользователя (он же `customerCreatorId` и `signerId`), `scope` — права,
`exp` — срок. Библиотеки для JWT в проекте нет и не нужно: формат — три части base64url и HMAC-SHA256.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

HEADER = {"alg": "HS256", "typ": "JWT"}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue(secret: bytes, claims: dict[str, Any]) -> str:
    head = _b64(json.dumps(HEADER, separators=(",", ":")).encode())
    body = _b64(json.dumps(claims, separators=(",", ":"), ensure_ascii=False).encode())
    sign = _b64(hmac.new(secret, f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sign}"


def read(secret: bytes, token: str, now_ts: float) -> dict[str, Any] | None:
    """Содержимое пропуска, если подпись верна и срок не вышел; иначе None."""
    try:
        head, body, sign = token.split(".")
        want = hmac.new(secret, f"{head}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(want, _unb64(sign)):
            return None
        if json.loads(_unb64(head)).get("alg") != "HS256":
            return None
        claims = json.loads(_unb64(body))
    except (ValueError, TypeError):
        return None
    if not isinstance(claims, dict) or float(claims.get("exp") or 0) <= now_ts:
        return None
    return claims


def peek(token: str) -> dict[str, Any]:
    """Содержимое пропуска без проверки подписи — для переходника: проверяет пропуск банк, а не помощник."""
    try:
        claims = json.loads(_unb64(token.split(".")[1]))
    except (ValueError, TypeError, IndexError):
        return {}
    return claims if isinstance(claims, dict) else {}

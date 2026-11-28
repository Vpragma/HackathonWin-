"""Что нельзя передать через MCP: пропуска, коды подписи и «чей это счёт».

Личность определяет только пропуск, с которым запущен сервер (HW_MCP_ACCESS_TOKEN), — не аргументы инструмента.
Подписывает только человек в интернет-банке, поэтому ни пропуска подписи, ни кода сервер не принимает.
"""

from __future__ import annotations

from typing import Any

FORBIDDEN_ARG_KEYS = frozenset(
    {
        "access_token",
        "sign_token",
        "phone_token",
        "token",
        "authorization",
        "password",
        "pin",
        "code",
        "otp",
        "sms_code",
        "signature_code",
        "challenge_id",
        "client_id",
        "user_id",
        "owner",
        "as_client",
    }
)


def forbidden_keys(value: Any, path: str = "") -> list[str]:
    """Пути к запрещённым полям в аргументах, на любой глубине. Пустой список — можно отправлять."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, inner in value.items():
            name = str(key)
            low = name.strip().lower()
            where = f"{path}.{name}" if path else name
            if low in FORBIDDEN_ARG_KEYS or "token" in low:
                found.append(where)
            found += forbidden_keys(inner, where)
    elif isinstance(value, list):
        for i, inner in enumerate(value):
            found += forbidden_keys(inner, f"{path}[{i}]")
    return found

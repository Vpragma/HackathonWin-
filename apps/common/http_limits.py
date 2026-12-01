"""Пределы соединений помощника с соседними сервисами: банки, реестры, служебные точки.

`httpx.Limits(keepalive_expiry=…)` без двух других чисел снимает пределы httpx вовсе: соединений становится сколько угодно. Поэтому
все три числа названы прямо — прежние 100 и 20, короче только срок простоя (круг 3 проверяющих, С18).
"""

# ruff: noqa: E501  — пояснение

from __future__ import annotations

import httpx

from apps.common.settings import IDLE_CONNECTION_S

MAX_CONNECTIONS, MAX_IDLE = 100, 20  # столько держит httpx по умолчанию

LIMITS = httpx.Limits(
    max_connections=MAX_CONNECTIONS, max_keepalive_connections=MAX_IDLE, keepalive_expiry=IDLE_CONNECTION_S
)

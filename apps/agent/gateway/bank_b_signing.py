"""Адаптер подписи банка Б: только для модуля подтверждения (`apps/agent/confirm`).

Как и у банка А, принимает `sign_token` — пропуск «подпись», который интерфейс банка передаёт по нажатию
человека. Оркестратор, реестр операций и провайдеры модели этот модуль не импортируют.
"""

from __future__ import annotations

from apps.agent.gateway.bank_a_signing import BankASigningGateway
from apps.agent.gateway.bank_b import BankBWire


class BankBSigningGateway(BankBWire, BankASigningGateway):
    """`SigningGateway` банка Б: те же шаги, формат банка Б."""

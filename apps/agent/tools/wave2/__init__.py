"""Операции второй волны (docs/03, раздел 6): по файлу на операцию. Владелец подкаталога — dev-bank (Р-45).

Подключение (dev-agent): `register_all(registry)` в сборке реестра и `PHRASES` из `phrases.py` для заглушки.
Классы — только READ и DRAFT; черновики — через `create_document` (и `create_payment_draft` для платежа
в бюджет и повтора платежа). Импортов модуля подтверждения и `SigningGateway` здесь нет.
"""

from __future__ import annotations

from apps.agent.tools.registry import Operation, Registry
from apps.agent.tools.wave2 import acquiring, analytics, debtors, forecast, reconcile, statement_export, tariffs

READ_OPERATIONS: list[Operation] = [
    forecast.OPERATION,
    analytics.OPERATION,
    statement_export.OPERATION,
    reconcile.OPERATION,
    debtors.OPERATION,
    acquiring.OPERATION,
    tariffs.OPERATION,
]
DRAFT_OPERATIONS: list[Operation] = []
OPERATIONS: list[Operation] = [*READ_OPERATIONS, *DRAFT_OPERATIONS]


def register_all(registry: Registry) -> None:
    """Добавить в реестр все операции второй волны. Регистрация сама отвергнет класс, кроме READ и DRAFT."""
    for op in OPERATIONS:
        registry.register(op)

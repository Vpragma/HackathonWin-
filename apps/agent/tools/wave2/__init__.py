"""Операции второй волны (docs/03, раздел 6): по файлу на операцию. Владелец подкаталога — dev-bank (Р-45).

Подключение (dev-agent): `register_all(registry)` в сборке реестра и `PHRASES` из `phrases.py` для заглушки.
Классы — только READ и DRAFT; черновики — через `create_document` (и `create_payment_draft` для платежа
в бюджет и повтора платежа). Импортов модуля подтверждения и `SigningGateway` здесь нет.
"""

from __future__ import annotations

from apps.agent.tools.registry import Operation, Registry
from apps.agent.tools.wave2 import (
    acquiring,
    analytics,
    assistant_rule,
    batch,
    batch_file,
    budget,
    card,
    certificate,
    counterparty_new,
    credit,
    debtors,
    deposit,
    digest,
    forecast,
    fx,
    invoice_issue,
    operator_handoff,
    order_pdf,
    own_transfer,
    payee_check,
    reconcile,
    reminder,
    repeat,
    salary,
    schedule,
    statement_export,
    tariffs,
)

READ_OPERATIONS: list[Operation] = [
    forecast.OPERATION,
    analytics.OPERATION,
    statement_export.OPERATION,
    reconcile.OPERATION,
    debtors.OPERATION,
    acquiring.OPERATION,
    tariffs.OPERATION,
    digest.OPERATION,
    payee_check.OPERATION,
    order_pdf.OPERATION,
]
DRAFT_OPERATIONS: list[Operation] = [
    counterparty_new.OPERATION,
    repeat.OPERATION,
    schedule.OPERATION,
    batch.OPERATION,
    batch_file.OPERATION,
    own_transfer.OPERATION,
    salary.OPERATION,
    budget.OPERATION,
    invoice_issue.OPERATION,
    card.OPERATION,
    fx.OPERATION,
    deposit.OPERATION,
    credit.OPERATION,
    certificate.OPERATION,
    operator_handoff.OPERATION,
    reminder.OPERATION,
    assistant_rule.OPERATION,
]
OPERATIONS: list[Operation] = [*READ_OPERATIONS, *DRAFT_OPERATIONS]


def register_all(registry: Registry) -> None:
    """Добавить в реестр все операции второй волны. Регистрация сама отвергнет класс, кроме READ и DRAFT."""
    for op in OPERATIONS:
        registry.register(op)

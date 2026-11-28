"""Операции «Деньги под контролем» (docs/10): выписка с отбором, расходы и графики, находки экономии,
карты с возвратом, кредит и досрочное погашение.

Классы — только READ и DRAFT. Считает банк (общий код apps/common/moneylogic.py); черновики — через
`create_document`. Импортов модуля подтверждения и `SigningGateway` здесь нет.
"""

from __future__ import annotations

from apps.agent.tools.money.drafts import DRAFT_OPERATIONS
from apps.agent.tools.money.reads import READ_OPERATIONS
from apps.agent.tools.registry import Operation, Registry

OPERATIONS: list[Operation] = [*READ_OPERATIONS, *DRAFT_OPERATIONS]


def register_all(registry: Registry) -> None:
    for op in OPERATIONS:
        registry.register(op)

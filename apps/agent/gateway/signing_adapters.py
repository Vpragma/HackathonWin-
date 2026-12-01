"""Какой адаптер подписи у какого банка. Нужен только модулю подтверждения (`apps/agent/confirm/signing.py`).

Новый банк добавляется сюда строкой: модуль подтверждения о банках не знает. Оркестратор, реестр операций и провайдеры
модели этот модуль не импортируют — как и сами адаптеры подписи: на это тест по графу импортов.
"""

from __future__ import annotations

from typing import Any

from apps.agent.gateway.bank_a_signing import BankASigningGateway
from apps.agent.gateway.bank_b_signing import BankBSigningGateway
from apps.agent.gateway.bank_tz_signing import BankTzSigningGateway
from apps.agent.gateway.factory import BankConnector
from apps.agent.gateway.memory_signing import MemorySigningGateway
from apps.common.bank import SigningGateway

ADAPTERS: dict[str, Any] = {"a": BankASigningGateway, "b": BankBSigningGateway, "tz": BankTzSigningGateway}


def signing_adapter(connector: BankConnector, sign_token: str, *, trace_id: str | None = None) -> SigningGateway:
    """Адаптер подписи банка, в который вошёл человек: подпись уходит в этот банк и в его формате."""
    if connector.memory_bank is not None:
        return MemorySigningGateway(connector.memory_bank, sign_token)
    bank = connector.pick()
    return ADAPTERS[bank](
        connector.client_of(bank),
        sign_token,
        trace_id=trace_id,
        channel="web",
        read_timeout_s=connector.settings.bank_read_timeout_s,
        write_timeout_s=connector.settings.bank_write_timeout_s,
    )

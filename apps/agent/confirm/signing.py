"""Единственное место, где создаётся адаптер подписи (`SigningGateway`).

Он собирается из общих ресурсов подключения к банку и пропуска «подпись», который пришёл в запросе
интерфейса банка по нажатию человека. Оркестратор, реестр и провайдеры модели этот модуль не импортируют.
"""

from __future__ import annotations

from apps.agent.gateway.bank_a_signing import BankASigningGateway
from apps.agent.gateway.bank_b_signing import BankBSigningGateway
from apps.agent.gateway.factory import BankConnector
from apps.agent.gateway.memory_signing import MemorySigningGateway
from apps.common.bank import SigningGateway


def signing_gateway(connector: BankConnector, sign_token: str, *, trace_id: str | None = None) -> SigningGateway:
    if connector.memory_bank is not None:
        return MemorySigningGateway(connector.memory_bank, sign_token)
    assert connector.http is not None and connector.http_b is not None
    if connector.pick() == "b":  # человек вошёл в банк Б — подпись уходит в банк Б и в его формате
        return BankBSigningGateway(
            connector.http_b,
            sign_token,
            trace_id=trace_id,
            channel="web",
            read_timeout_s=connector.settings.bank_read_timeout_s,
            write_timeout_s=connector.settings.bank_write_timeout_s,
        )
    return BankASigningGateway(
        connector.http,
        sign_token,
        trace_id=trace_id,
        channel="web",
        read_timeout_s=connector.settings.bank_read_timeout_s,
        write_timeout_s=connector.settings.bank_write_timeout_s,
    )

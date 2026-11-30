"""Единственное место, где создаётся адаптер подписи (`SigningGateway`).

Он собирается из общих ресурсов подключения к банку и пропуска «подпись», который пришёл в запросе
интерфейса банка по нажатию человека. Какой адаптер у какого банка — в `gateway/signing_adapters.py`: модуль
подтверждения о банках не знает. Оркестратор, реестр и провайдеры модели этот модуль не импортируют.
"""

from __future__ import annotations

from apps.agent.gateway.factory import BankConnector
from apps.agent.gateway.signing_adapters import signing_adapter
from apps.common.bank import SigningGateway


def signing_gateway(connector: BankConnector, sign_token: str, *, trace_id: str | None = None) -> SigningGateway:
    return signing_adapter(connector, sign_token, trace_id=trace_id)

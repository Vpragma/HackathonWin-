"""Адаптер банка Б: тот же `BankGateway`, другой формат API.

У банка Б свои адреса (`/open-api/v2/ledgers/{id}/rest`), свои имена полей (`sum`, `beneficiaryId`, `state`),
деньги числом с фиксированной точкой, свои коды статусов и ошибок, ответ в конверте. Всё это переводится
здесь, на границе: наружу адаптер отдаёт те же модели общего контракта (`apps/common/bank.py`), что и адаптер
банка А. Ни операции, ни политики, ни подтверждение о банке Б не знают.

Методы `BankGateway` у обоих HTTP-адаптеров общие; отличаются только три места — что уходит в банк, что из
него приходит и как выглядит ошибка. Формат банка Б описан в `apps/common/bank_b_wire.py`.
"""

from __future__ import annotations

from typing import Any

from apps.agent.gateway.money import BankAGatewayMoney
from apps.common import bank_b_wire as wire
from apps.common.bank import BankError, BankErrorCode


class BankBWire:
    """Перевод запросов и ответов в формат банка Б. Подмешивается к HTTP-адаптеру перед его базовым классом."""

    name = "bank_b"
    prefix: str

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.prefix = wire.BANK_B_PREFIX  # для записи «как помощник спросил банк»; адреса строит path_to_b

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        return wire.headers_to_b(super()._headers(idempotency_key))  # type: ignore[misc]

    def _outgoing(self, path: str, params: dict[str, Any] | None, json: Any) -> tuple[str, Any, Any]:
        return wire.path_to_b(path), wire.params_to_b(params) or None, None if json is None else wire.to_b(json)

    def _incoming(self, payload: Any) -> Any:
        if not (isinstance(payload, dict) and payload.get("ok") is True and "data" in payload):
            raise BankError(
                BankErrorCode.BANK_UNAVAILABLE, "Ответ банка не по контракту", details={"reason": "bad_body"}
            )
        return wire.from_b(payload["data"])

    def _error_body(self, payload: Any) -> Any:
        return wire.error_from_b(payload)


class BankBGateway(BankBWire, BankAGatewayMoney):
    """`BankGateway` банка Б: чтение и черновики по пропуску человека."""


async def _not_in_bank_b(*_args: object, **_kwargs: object) -> None:
    raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Банк Б не присылает коды подписи в Telegram")


# Банк Б кодов в Telegram не шлёт и гасить коды по просьбе не умеет: честный отказ, а не вызов в пустоту.
BankBGateway.link_phone = _not_in_bank_b  # type: ignore[method-assign,assignment]
BankBGateway.void_codes = _not_in_bank_b  # type: ignore[method-assign,assignment]

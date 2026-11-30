"""Чужой банк для проверок: те же данные, что в банке в памяти, но свои номера («P-303», UUID, просто число), и чего-то
в нём нет — счетов на оплату, предпроверки, комиссии в документе. Так помощник встретит банк организаторов."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from pydantic import BaseModel

from apps.agent.gateway.adapter_kit import not_in_api
from apps.agent.tests.conftest import Service
from apps.common.bank import BankError, BankErrorCode, CounterpartyMatch

OWN_ID = re.compile(r"(cp|acc|doc|inv|obl|tpl|sch|card|dep|loan|emp|tx)_[A-Za-z0-9_]+")
STYLES: dict[str, Callable[[int, str], str]] = {
    "letters": lambda n, own: f"P-{300 + n}",
    "uuid": lambda n, own: str(uuid.uuid5(uuid.NAMESPACE_URL, own)),
    "number": lambda n, own: str(700000 + n),
    "nine_digits": lambda n, own: str(993000000 + n),  # похож на УНП, но это номер карточки
}


class Numbers:
    """Перевод номеров туда и обратно: один на все обращения к банку."""

    def __init__(self, style: str) -> None:
        self.make = STYLES[style]
        self.out: dict[str, str] = {}
        self.back: dict[str, str] = {}

    def foreign(self, own: str) -> str:
        if own not in self.out:
            new = self.make(len(self.out) + 1, own)
            self.out[own], self.back[new] = new, own
        return self.out[own]

    def outward(self, node: Any) -> Any:
        if isinstance(node, str):
            return self.foreign(node) if OWN_ID.fullmatch(node) else node
        if isinstance(node, list):
            return [self.outward(x) for x in node]
        if isinstance(node, dict):
            return {k: self.outward(v) for k, v in node.items()}
        return node

    def inward(self, node: Any) -> Any:
        if isinstance(node, str):
            return self.back.get(node, node)
        if isinstance(node, list | tuple):
            return [self.inward(x) for x in node]
        if isinstance(node, dict):
            return {k: self.inward(v) for k, v in node.items()}
        if isinstance(node, BaseModel):
            return type(node).model_validate(self.inward(node.model_dump(mode="json", exclude_unset=True)))
        return node

    def reply(self, result: Any) -> Any:
        if isinstance(result, list):
            return [self.reply(x) for x in result]
        if isinstance(result, BaseModel):
            return type(result).model_validate(self.outward(result.model_dump(mode="json", exclude_unset=True)))
        return result


class ForeignGateway:
    """Обёртка над банком в памяти: чужие номера и пробелы в API."""

    def __init__(self, inner: Any, numbers: Numbers | None, absent: set[str], down: set[str], no_fee: str) -> None:
        self._inner, self._numbers = inner, numbers
        self._absent, self._down, self._no_fee = absent, down, no_fee

    def __getattr__(self, name: str) -> Any:
        method = getattr(self._inner, name)
        if not callable(method):
            return method

        async def call(*args: Any, **kwargs: Any) -> Any:
            if name in self._absent:
                raise not_in_api(name)
            if name in self._down:
                raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Банк не ответил")
            if self._numbers is not None:
                args, kwargs = tuple(self._numbers.inward(list(args))), self._numbers.inward(kwargs)
            if name == "search_counterparties" and not str(args[0]).strip():
                # пустой запрос — справочник целиком, как отвечают банки по HTTP
                rows = self._inner._client("search_counterparties").counterparties.values()
                got: Any = [CounterpartyMatch(counterparty=cp, score=1.0) for cp in rows]
            else:
                got = self._without_fee(name, await method(*args, **kwargs))
            return got if self._numbers is None else self._numbers.reply(got)

        return call

    def _without_fee(self, name: str, got: Any) -> Any:
        if self._no_fee and name == "precheck_payment":
            data = got.model_dump(mode="json")
            after = f"{got.available - (got.total_debit - got.fee):.2f}"
            return type(got).model_validate({**data, "fee": "0.00", "fee_known": False, "available_after": after,
                                             "total_debit": f"{got.total_debit - got.fee:.2f}"})  # fmt: skip
        if self._no_fee == "never" and isinstance(got, BaseModel) and "total_debit" in type(got).model_fields:
            left = got.model_dump(mode="json", exclude={"fee", "total_debit"}, exclude_unset=True)
            return type(got).model_validate(left)
        return got


@contextmanager
def foreign(svc: Service, *, style: str | None = None, absent: set[str] | None = None, down: set[str] | None = None,
            no_fee: str = "") -> Iterator[Numbers | None]:  # fmt: skip
    """На время проверки помощник видит чужой банк. `no_fee`: «late» — комиссия только в документе, «never» — нигде."""
    connector = svc.app.state.connector
    plain, numbers = connector.gateway, Numbers(style) if style else None

    def gateway(*args: Any, **kwargs: Any) -> ForeignGateway:
        return ForeignGateway(plain(*args, **kwargs), numbers, absent or set(), down or set(), no_fee)

    connector.gateway = gateway
    try:
        yield numbers
    finally:
        del connector.gateway

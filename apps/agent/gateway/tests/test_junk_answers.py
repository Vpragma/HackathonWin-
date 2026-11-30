"""Банк ответил не тем: пустым телом, чужим телом, страницей входа. Ни один такой ответ не становится данными —
«счетов нет» и «банк сломался» для человека разные вещи (нашёл договорный набор, 30.11)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal

import httpx
import pytest

from apps.agent.gateway.bank_b import BankBGateway
from apps.agent.gateway.money import BankAGatewayMoney
from apps.common.bank import BankError, BankErrorCode, PaymentDraftInput

JUNK: dict[str, Callable[[], httpx.Response]] = {
    "html": lambda: httpx.Response(200, text="<html>вход</html>"),
    "foreign": lambda: httpx.Response(200, json={"unexpected": True}),
    "string": lambda: httpx.Response(200, json="ok"),
    "null": lambda: httpx.Response(200, json=None),
    "items_null": lambda: httpx.Response(200, json={"items": None}),
    "empty": lambda: httpx.Response(200),
    "no_content": lambda: httpx.Response(204),
}
DRAFT = PaymentDraftInput(
    from_account_id="acc_x", counterparty_id="cp_x", amount=Decimal("10.00"), purpose="Оплата по договору"
)
DAY = date(2026, 11, 25)
CALLS: dict[str, Callable[[BankAGatewayMoney], Awaitable[object]]] = {
    "list_accounts": lambda g: g.list_accounts(),
    "list_transactions": lambda g: g.list_transactions("acc_x", DAY, DAY),
    "search_counterparties": lambda g: g.search_counterparties("Тест"),
    "list_invoices": lambda g: g.list_invoices("incoming"),
    "list_obligations": lambda g: g.list_obligations(DAY, DAY),
    "get_tariffs": lambda g: g.get_tariffs(),
    "list_documents": lambda g: g.list_documents(),
    "get_balance": lambda g: g.get_balance("acc_x"),
    "get_capabilities": lambda g: g.get_capabilities(),
    "precheck_payment": lambda g: g.precheck_payment(DRAFT),
    "create_payment_draft": lambda g: g.create_payment_draft(DRAFT, idempotency_key="k"),
}


@pytest.mark.parametrize("make", [BankAGatewayMoney, BankBGateway])
@pytest.mark.parametrize("junk", sorted(JUNK))
@pytest.mark.parametrize("name", sorted(CALLS))
async def test_junk_never_becomes_data(make: type, junk: str, name: str) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: JUNK[junk]()), base_url="http://bank.test")
    with pytest.raises(BankError) as err:
        await CALLS[name](make(client, "pass"))
    assert err.value.code in (BankErrorCode.BANK_UNAVAILABLE, BankErrorCode.STATUS_UNKNOWN), err.value

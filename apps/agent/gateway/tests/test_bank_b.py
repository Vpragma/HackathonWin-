"""Адаптер банка Б: ходит только в API для партнёров, говорит на языке банка Б, а наружу отдаёт общий контракт.

Контракт `BankGateway` на банке Б проверяют общие наборы (`test_contract.py`, `test_money_contract.py`,
`wave2/tests`) — те же тесты, что на банке А и на банке в памяти. Здесь — то, что отличает именно этот адаптер.
"""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.gateway.bank_b import BankBGateway
from apps.agent.gateway.bank_b_signing import BankBSigningGateway
from apps.common import bank_b_wire as wire
from apps.common.bank import (
    SIGN_METHODS,
    BankError,
    BankErrorCode,
    BankGateway,
    DocStatus,
    PaymentDraftInput,
    SigningGateway,
)
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.seed_b import OVERDRAFT_MAIN, TARGET_MAIN_BYN
from apps.mockbank_b.app import create_app

pytestmark = pytest.mark.contract
NOW = "2026-11-25T10:00:00+03:00"


class Recorder(httpx.AsyncBaseTransport):
    """Пропускает запросы в банк и запоминает их: по ним видно, куда и какими словами ходит адаптер."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.seen: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return await self.inner.handle_async_request(request)


def live() -> tuple[BankBGateway, Recorder, str]:
    app = create_app(load_settings(), FixedClock(NOW), db_path=":memory:", service_key="k", processing_delay_ms=0)
    token = TestClient(app).post("/v1/auth/demo-login", json={"profile": "main"}).json()["access_token"]
    rec = Recorder(httpx.ASGITransport(app=app))
    http = httpx.AsyncClient(base_url="http://bank-b.test", transport=rec)
    return BankBGateway(http, token, trace_id="tr_b", channel="agent"), rec, token


def mock(handler) -> BankBGateway:
    client = httpx.AsyncClient(base_url="http://bank-b.test", transport=httpx.MockTransport(handler))
    return BankBGateway(client, "access_tok", trace_id="tr_1")


@pytest.mark.security
def test_bank_b_gateway_has_no_sign_methods() -> None:
    """Неприкосновенное № 1 действует и для второго банка: у шлюза помощника нет подписи."""
    assert not (SIGN_METHODS & set(dir(BankBGateway)))
    client = httpx.AsyncClient(base_url="http://bank-b.test")
    assert isinstance(BankBGateway(client, "access_tok"), BankGateway)
    assert isinstance(BankBSigningGateway(client, "sign_tok"), SigningGateway)


async def test_adapter_talks_only_to_partner_api_in_bank_b_words() -> None:
    gw, rec, token = live()
    profile = await gw.get_profile()
    accounts = await gw.list_accounts()
    main = next(acc for acc in accounts if acc.is_default)
    balance = await gw.get_balance(main.id)
    gurko = (await gw.search_counterparties("Гурко Павлу"))[0].counterparty
    doc = await gw.create_payment_draft(
        PaymentDraftInput(from_account_id=main.id, counterparty_id=gurko.id, amount=Decimal("150.00"),
                          purpose="Оплата аренды за ноябрь 2026, без НДС", purpose_code="2305"),
        idempotency_key="k-b-1",
    )  # fmt: skip
    cancelled = await gw.cancel_draft(doc.id, idempotency_key="k-b-2")
    with pytest.raises(BankError) as err:
        await gw.get_document("doc_нет")

    # наружу — общий контракт: те же модели и типы, что у банка А
    assert profile.unp.startswith("99") and balance.balance == TARGET_MAIN_BYN
    assert balance.overdraft == OVERDRAFT_MAIN and balance.available == TARGET_MAIN_BYN + OVERDRAFT_MAIN
    assert doc.status is DocStatus.DRAFT and doc.amount == Decimal("150.00") and doc.created_via == "agent"
    assert cancelled.status is DocStatus.CANCELLED
    assert err.value.code is BankErrorCode.NOT_FOUND

    # в банк — только его API для партнёров и только его словами
    assert len(rec.seen) == 7
    for request in rec.seen:
        assert request.url.path.startswith(wire.BANK_B_PREFIX + "/"), request.url.path
        assert "authorization" not in request.headers
        assert request.headers[wire.B_HEADER_SESSION] == token
        assert request.headers[wire.B_HEADER_TRACE] == "tr_b"
    paths = [request.url.path for request in rec.seen]
    assert f"/open-api/v2/ledgers/{main.id}/rest" in paths and "/open-api/v2/customer" in paths
    created = next(r for r in rec.seen if r.method == "POST" and r.url.path == "/open-api/v2/orders")
    body = json.loads(created.content)
    assert body["sum"] == {"units": 15000, "scale": 2} and body["beneficiaryId"] == gurko.id
    assert body["purposeCode"] == "2305"
    assert body["debitLedgerId"] == main.id and "amount" not in body and "counterparty_id" not in body
    assert created.headers[wire.B_HEADER_IDEMPOTENCY] == "k-b-1" and created.headers[wire.B_HEADER_CHANNEL] == "agent"


async def test_answer_in_another_format_is_not_trusted() -> None:
    """Банк ответил не в своём формате (например, прокси подменил тело) — это «банк недоступен», а не данные."""
    gw = mock(lambda r: httpx.Response(200, json={"items": []}))
    with pytest.raises(BankError) as err:
        await gw.list_accounts()
    assert err.value.code is BankErrorCode.BANK_UNAVAILABLE and err.value.details == {"reason": "bad_body"}


async def test_errors_of_bank_b_become_typed_errors() -> None:
    fault = {"ok": False, "fault": {"kind": "E_NO_FUNDS", "text": "Не хватает денег", "at": "sum",
                                    "info": {"freeRest": {"units": 487040, "scale": 2}}}}  # fmt: skip
    gw = mock(lambda r: httpx.Response(422, json=fault))
    with pytest.raises(BankError) as err:
        await gw.get_balance("acc_1")
    assert err.value.code is BankErrorCode.INSUFFICIENT_FUNDS and err.value.field == "amount"
    assert err.value.details == {"available": "4870.40"}

    # шлюз перед банком ответил 502/504 без тела банка — это связь, а не ошибка банка
    for status, code in ((502, BankErrorCode.BANK_UNAVAILABLE), (503, BankErrorCode.BANK_UNAVAILABLE)):
        gw = mock(lambda r, s=status: httpx.Response(s, text="Bad Gateway"))
        with pytest.raises(BankError) as err:
            await gw.list_accounts()
        assert err.value.code is code
    gw = mock(lambda r: httpx.Response(504, text="timeout"))
    with pytest.raises(BankError) as err:
        await gw.cancel_draft("doc_1", idempotency_key="k")
    assert err.value.code is BankErrorCode.STATUS_UNKNOWN  # запись без ответа: статус неизвестен, а не «не вышло»
    # тело в формате банка А от банка Б — не его ошибка: не по контракту
    gw = mock(lambda r: httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "нет"}}))
    with pytest.raises(BankError) as err:
        await gw.get_document("doc_1")
    assert err.value.code is BankErrorCode.BANK_UNAVAILABLE

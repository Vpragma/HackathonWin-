"""Адаптер банка А по HTTP: заголовки, разбор ошибок и тайм-ауты — на подменённом транспорте, без сети."""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from apps.agent.gateway.bank_a import BankAGateway
from apps.agent.gateway.bank_a_signing import BankASigningGateway
from apps.agent.gateway.factory import BankConnector
from apps.agent.gateway.memory import MemoryGateway
from apps.common.bank import SIGN_METHODS, BankError, BankErrorCode, BankGateway, PaymentDraftInput, SigningGateway
from apps.common.settings import load_settings

pytestmark = pytest.mark.contract


def make(handler) -> BankAGateway:
    client = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.MockTransport(handler))
    return BankAGateway(client, "access_tok", trace_id="tr_1", channel="agent")


def draft() -> PaymentDraftInput:
    return PaymentDraftInput(
        from_account_id="acc_byn", counterparty_id="cp_kovalev", amount=Decimal("800.00"), purpose="Аренда"
    )


def test_gateway_adapters_have_no_sign_methods():
    for cls in (BankAGateway, MemoryGateway):
        assert not (SIGN_METHODS & set(dir(cls))), cls
    assert isinstance(make(lambda r: httpx.Response(200)), BankGateway)
    client = httpx.AsyncClient(base_url="http://bank.test")
    assert isinstance(BankASigningGateway(client, "sign_tok"), SigningGateway)


async def test_headers_and_list_envelope():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "acc_byn",
                        "kind": "current",
                        "title": "Расчётный счёт BYN",
                        "iban": "BY20XUCB30130000000100010001",
                        "currency": "BYN",
                        "balance": {
                            "account_id": "acc_byn",
                            "currency": "BYN",
                            "balance": "1.00",
                            "available": "1.00",
                            "as_of": "2026-11-28T12:00:00+03:00",
                        },
                    }
                ],
                "next_cursor": None,
            },
        )

    accounts = await make(handler).list_accounts()
    assert [a.id for a in accounts] == ["acc_byn"]
    assert seen["path"] == "/v1/accounts"
    assert seen["headers"]["authorization"] == "Bearer access_tok"
    assert seen["headers"]["x-trace-id"] == "tr_1"
    assert seen["headers"]["x-channel"] == "agent"
    assert "idempotency-key" not in seen["headers"]


async def test_writes_carry_idempotency_key_and_money_as_string():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("idempotency-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            201,
            json={
                "id": "doc_1",
                "number": "57",
                "status": "DRAFT",
                "fingerprint": "sha256:x",
                "created_at": "2026-11-28T12:00:00+03:00",
            },
        )

    doc = await make(handler).create_payment_draft(draft(), idempotency_key="k1")
    assert doc.id == "doc_1"
    assert seen["key"] == "k1"
    assert seen["body"]["amount"] == "800.00"


async def test_error_body_becomes_bank_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            422,
            json={
                "error": {
                    "code": "INVALID_REQUISITES",
                    "message": "IBAN",
                    "field": "payee.iban",
                    "details": {"reason": "checksum"},
                }
            },
        )

    with pytest.raises(BankError) as err:
        await make(handler).create_payment_draft(draft(), idempotency_key="k2")
    assert err.value.code is BankErrorCode.INVALID_REQUISITES
    assert err.value.field == "payee.iban"
    assert err.value.details == {"reason": "checksum"}


async def test_read_timeout_is_bank_unavailable_and_write_timeout_is_status_unknown():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    gw = make(handler)
    with pytest.raises(BankError) as read_err:
        await gw.get_balance("acc_byn")
    assert read_err.value.code is BankErrorCode.BANK_UNAVAILABLE
    with pytest.raises(BankError) as write_err:
        await gw.create_payment_draft(draft(), idempotency_key="k3")
    assert write_err.value.code is BankErrorCode.STATUS_UNKNOWN
    assert write_err.value.details["idempotency_key"] == "k3"


async def test_connection_error_and_garbage_are_bank_errors_only():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(BankError) as err:
        await make(refuse).list_accounts()
    assert err.value.code is BankErrorCode.BANK_UNAVAILABLE

    def garbage(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"nonsense": True}]})

    with pytest.raises(BankError) as err2:
        await make(garbage).list_accounts()
    assert err2.value.code is BankErrorCode.BANK_UNAVAILABLE

    def html_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="<html>oops</html>")

    with pytest.raises(BankError):
        await make(html_500).get_tariffs()


def test_connector_by_setting():
    mem = BankConnector(load_settings(AGENT_BANK_ADAPTER="memory"))
    assert mem.memory_bank is not None
    assert isinstance(mem.gateway("x"), MemoryGateway)
    http = BankConnector(load_settings(AGENT_BANK_ADAPTER="a"))
    assert isinstance(http.gateway("x", trace_id="t"), BankAGateway)

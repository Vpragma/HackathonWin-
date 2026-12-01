"""Аудит 02.12 (work/human/2026-12-02-0110-audit.md): списание при любом чтении, копии посетителей, выход, повтор.

Данные — свой набор (`work/tz/data-v2`): он всегда в git.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import ROOT, load_settings
from apps.mockbank_tz.app import create_app

MAIN = 2000000020
NEW = {"docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT"}


class Bank:
    def __init__(self, *, delay_ms: int = 1000, isolated: bool = False) -> None:
        self.clock = FixedClock("2026-12-01T10:00:00+03:00")
        self.app = create_app(load_settings(), self.clock, data_dir=ROOT / "work" / "tz" / "data-v2", service_key="k",
                              processing_delay_ms=delay_ms, isolated=isolated)  # fmt: skip
        self.http = TestClient(self.app)

    def login(self, visitor: str | None = None, client_id: int = MAIN) -> dict[str, Any]:
        body: dict[str, Any] = {"clientId": client_id}
        if visitor:
            body["visitor"] = visitor
        r = self.http.post("/internal/v1/login", json=body)
        assert r.status_code == 200, r.text
        return r.json()

    @staticmethod
    def head(token: str, key: str | None = None) -> dict[str, str]:
        out = {"Authorization": f"Bearer {token}", "X-Request-ID": str(uuid.uuid4())}
        return {**out, "X-Idempotency-Key": key} if key else out

    def create(self, me: dict[str, Any], key: str | None = None):  # noqa: ANN201
        body = {**NEW, "customerCreatorId": me["userId"]}
        return self.http.post(f"/api/v1/clients/{MAIN}/documents", json=body,
                              headers=self.head(me["accessToken"], key or str(uuid.uuid4())))  # fmt: skip

    def documents(self, me: dict[str, Any]) -> list[dict[str, Any]]:
        r = self.http.get(f"/api/v1/clients/{MAIN}/documents?limit=100", headers=self.head(me["accessToken"]))
        assert r.status_code == 200, r.text
        return r.json()

    def balance(self, me: dict[str, Any], account: str) -> str:
        r = self.http.get(f"/api/v1/accounts/{account}/balance", headers=self.head(me["accessToken"]))
        assert r.status_code == 200, r.text
        return r.json()["balance"]


def value(doc: dict[str, Any], name: str) -> str:
    return next((a["value"] or "" for a in doc["attributes"] if a["enumName"] == name), "")


def signed(bank: Bank, me: dict[str, Any], amount: str) -> tuple[int, str]:
    """Подписанный платёж по образцу исполненного: номер документа и счёт списания."""
    sample = next(d for d in bank.documents(me) if d["status"]["id"] == 17041 and value(d, "PAYMENT_PURPOSE")
                  and value(d, "COMMON_COLUMNS_CUSTOMER_UNP") == bank.app.state.bank.client(MAIN)["unp"])  # fmt: skip
    skip = ("COMMON_COLUMNS_CUSTOMER_UNP", "COMMON_COLUMNS_DOC_REFERENCE", "COMMON_COLUMNS_DATE_RECEIVED",
            "COMMON_COLUMNS_DATE_EXECUTION")  # fmt: skip
    attrs = [{**a} for a in sample["attributes"] if a["enumName"] not in skip]
    for a in attrs:
        if a["enumName"] == "COMMON_COLUMNS_AMOUNT":
            a["value"] = amount
    doc_id = bank.create(me).json()["id"]
    path = f"/api/v1/clients/{MAIN}/documents/{doc_id}"
    r = bank.http.patch(path, json={"attributes": attrs}, headers=bank.head(me["accessToken"]))
    assert r.json()["status"]["id"] == 17010, r.text
    otp = f"/internal/v1/clients/{MAIN}/documents/{doc_id}/otp"
    assert bank.http.post(otp, headers=bank.head(me["signToken"])).status_code == 200
    sms = bank.http.get("/internal/v1/phone/messages", headers=bank.head(me["phoneToken"])).json()[-1]
    body = {"signerId": me["userId"], "signType": "OTP_SMS", "signature": sms["code"]}
    r = bank.http.post(path + "/sign", json=body, headers=bank.head(me["signToken"], str(uuid.uuid4())))
    assert r.json()["status"]["id"] == 17020, r.text
    return doc_id, value(sample, "COMMON_COLUMNS_CUSTOMER_ACCOUNT")


def test_balance_alone_sees_the_executed_payment_and_takes_it_once():
    bank = Bank()
    me = bank.login()
    doc_id, account = signed(bank, me, "100.00")
    before = bank.balance(me, account)
    bank.clock.advance(seconds=60)
    first = bank.balance(me, account)  # документы не читали: остаток — первый запрос после подписи
    assert round(float(before) - float(first), 2) == 100.0
    assert bank.balance(me, account) == first  # второе чтение второй раз не списывает
    doc = next(d for d in bank.documents(me) if d["id"] == doc_id)
    assert doc["status"]["id"] == 17041 and bank.balance(me, account) == first


def test_repeat_with_the_same_key_returns_the_same_document():
    bank = Bank()
    me = bank.login()
    key = str(uuid.uuid4())
    assert bank.create(me, key).json()["id"] == bank.create(me, key).json()["id"]
    assert bank.create(me).json()["id"] != bank.create(me, key).json()["id"]


def test_writes_have_no_empty_fault():
    bank = Bank()
    head = bank.head(bank.login()["accessToken"])
    for endpoint in ("create", "fill", "sign"):
        assert bank.http.put(f"/internal/v1/faults/{endpoint}", json={"mode": "empty"}, headers=head).status_code == 400
        assert bank.http.put(f"/internal/v1/faults/{endpoint}", json={"mode": "500"}, headers=head).status_code == 200
    assert bank.http.put("/internal/v1/faults/documents", json={"mode": "empty"}, headers=head).status_code == 200


@pytest.mark.security
def test_visitors_do_not_see_each_other():
    bank = Bank(isolated=True)
    one, two = bank.login("visitor-0000-0000-0001"), bank.login("visitor-0000-0000-0002")
    count = len(bank.documents(two))
    mine = bank.create(one).json()["id"]
    assert len(bank.documents(one)) == count + 1 and len(bank.documents(two)) == count
    assert bank.create(two).json()["id"] != mine  # номера у копий общие: документ одного не примут за чужой
    head = bank.head(one["accessToken"])
    bank.http.put("/internal/v1/faults/documents", json={"mode": "500"}, headers=head)
    assert bank.http.get(f"/api/v1/clients/{MAIN}/documents", headers=head).status_code == 500
    assert len(bank.documents(two)) == count + 1
    # журнал действий — тоже свой
    log = bank.http.get("/internal/v1/actions", headers=bank.head(two["accessToken"])).json()
    assert log and all(x["status"] != 500 for x in log)
    # тот же посетитель вошёл снова (и другим клиентом) — его копия на месте
    bank.http.put("/internal/v1/faults/documents", json={"mode": "off"}, headers=head)
    assert any(d["id"] == mine for d in bank.documents(bank.login("visitor-0000-0000-0001")))
    # чужой документ подписать или прочитать нельзя: в своей копии его нет
    path = f"/api/v1/clients/{MAIN}/documents/{mine}"
    assert bank.http.patch(path, json={"attributes": []}, headers=bank.head(two["accessToken"])).status_code == 404


@pytest.mark.security
def test_without_a_number_a_visitor_still_gets_a_copy_of_their_own():
    bank = Bank(isolated=True)
    one, two = bank.login(), bank.login("../плохой номер")
    count = len(bank.documents(two))
    bank.create(one)
    assert len(bank.documents(two)) == count


@pytest.mark.security
def test_logout_revokes_all_three_passes():
    bank = Bank()
    me, other = bank.login(), bank.login()
    assert bank.http.post("/internal/v1/logout", json={}, headers=bank.head(me["accessToken"])).status_code == 200
    r = bank.http.get(f"/api/v1/clients/{MAIN}", headers=bank.head(me["accessToken"]))
    assert r.status_code == 401
    assert bank.http.get("/internal/v1/phone/messages", headers=bank.head(me["phoneToken"])).status_code == 401
    assert len(bank.documents(other)) > 0  # другой вход того же клиента живёт

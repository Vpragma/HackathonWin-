"""Банк из ТЗ: чужие данные по номеру (запись 02.12 08:15, п. 3). Два посетителя сайта (у каждого своя копия данных) —
посетитель Б не меняет, не подписывает и не ставит на паузу документ посетителя А, подставив его номер; к данным другого
клиента по номеру клиента — 403; сбои одного посетителя не видны другому."""

# ruff: noqa: E501

from __future__ import annotations

import uuid

import pytest

from apps.mockbank_tz.tests.test_audit import MAIN, Bank

pytestmark = pytest.mark.security


def test_visitor_cannot_touch_another_visitors_document():
    bank = Bank(isolated=True)
    one, two = bank.login("visitor-0000-0000-00a1"), bank.login("visitor-0000-0000-00b2")
    did = bank.create(one).json()["id"]
    before = next(d for d in bank.documents(one) if d["id"] == did)
    path = f"/api/v1/clients/{MAIN}/documents/{did}"
    acc, sig = bank.head(two["accessToken"]), bank.head(two["signToken"], str(uuid.uuid4()))
    assert bank.http.patch(path, json={"attributes": [{"enumName": "COMMON_COLUMNS_AMOUNT", "value": "999.00"}]}, headers=acc).status_code == 404
    assert bank.http.post(f"/internal/v1/clients/{MAIN}/documents/{did}/otp", headers=bank.head(two["signToken"])).status_code == 404
    assert bank.http.post(path + "/sign", json={"signerId": two["userId"], "signType": "OTP_SMS", "signature": "000000"}, headers=sig).status_code == 404
    assert bank.http.post(f"/internal/v1/clients/{MAIN}/documents/{did}/hold", json={"signals": ["x"]}, headers=acc).status_code == 404
    assert all(d["id"] != did for d in bank.documents(two))
    assert next(d for d in bank.documents(one) if d["id"] == did) == before


def test_another_client_by_number_is_closed():
    bank = Bank(isolated=True)
    OTHER = next(c["id"] for c in bank.http.get("/internal/v1/clients").json() if c["id"] != MAIN)  # noqa: N806
    me = bank.login("visitor-0000-0000-00c3")
    head = bank.head(me["accessToken"])
    for path in (f"/api/v1/clients/{OTHER}", f"/api/v1/clients/{OTHER}/documents", f"/api/v1/clients/{OTHER}/counterparties"):
        assert bank.http.get(path, headers=head).status_code == 403, path
    r = bank.http.post(f"/api/v1/clients/{OTHER}/documents", json={"docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT"}, headers=bank.head(me["accessToken"], str(uuid.uuid4())))
    assert r.status_code == 403
    other = bank.login("visitor-0000-0000-00c3", client_id=OTHER)
    account = bank.http.get(f"/api/v1/clients/{OTHER}", headers=bank.head(other["accessToken"])).json()["accounts"][0]
    number = account if isinstance(account, str) else account.get("accountNumber") or account.get("iban")
    assert bank.http.get(f"/api/v1/accounts/{number}/balance", headers=head).status_code in (403, 404)


def test_faults_of_one_visitor_do_not_reach_another():
    bank = Bank(isolated=True)
    one, two = bank.login("visitor-0000-0000-00d4"), bank.login("visitor-0000-0000-00e5")
    assert bank.http.put("/internal/v1/faults/client", json={"mode": "500"}, headers=bank.head(one["accessToken"])).status_code == 200
    assert bank.http.get(f"/api/v1/clients/{MAIN}", headers=bank.head(one["accessToken"])).status_code == 500
    assert bank.http.get(f"/api/v1/clients/{MAIN}", headers=bank.head(two["accessToken"])).status_code == 200
    assert bank.http.get("/internal/v1/faults", headers=bank.head(two["accessToken"])).json()["faults"] in ({}, [], None) or all(
        not v for v in bank.http.get("/internal/v1/faults", headers=bank.head(two["accessToken"])).json()["faults"].values()
    )


def test_original_documents_are_private_and_full_bank_preserves_current_visitors(monkeypatch):
    from apps.mockbank_tz import app

    monkeypatch.setattr(app, "MAX_BOXES", 2)
    bank = Bank(isolated=True)
    first, second = bank.login("visitor-private-a"), bank.login("visitor-private-b")
    doc = bank.documents(first)[0]
    value = not doc["isFavorite"]
    path = f"/api/v1/clients/{MAIN}/documents/{doc['id']}"
    bank.http.patch(path, json={"attributes": [], "isFavorite": value}, headers=bank.head(first["accessToken"])).raise_for_status()
    response = bank.http.post("/internal/v1/login", json={"clientId": MAIN, "visitor": "visitor-private-c"})
    assert response.status_code == 503
    for visitor, expected in ((first, value), (second, not value)):
        found = next(row for row in bank.documents(visitor) if row["id"] == doc["id"])
        assert found["isFavorite"] is expected

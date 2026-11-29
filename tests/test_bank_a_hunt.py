"""Охота на ошибки банка А через HTTP (docs/08, раздел 5): «плохие» действия придирчивого клиента и злоумышленника.

Каждое действие — отдельный тест: что бы ни прислали, банк отвечает типизированной ошибкой, а не падает, и ничего
лишнего не меняет. Банк поднимается внутри теста через create_app и TestClient, часы остановлены.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from tests.stack import ALIASES, CLOCK, need


class Bank:
    def __init__(self, client: TestClient, service: dict[str, str], clock: FixedClock) -> None:
        self.c = client
        self.service = service
        self.clock = clock
        self.labels: dict[str, str] = client.get("/_service/labels", headers=service).json()
        self.tokens = {
            u: client.post("/v1/auth/demo-login", json={"profile": p}).json()
            for u, p in (("ip1", "main"), ("ip2", "second"))
        }
        self._n = 0

    def label(self, name: str) -> str:
        for cand in (name, *ALIASES.get(name, ())):
            if f"@{cand}" in self.labels:
                return self.labels[f"@{cand}"]
        raise KeyError(name)

    def h(self, user: str = "ip1", kind: str = "access", key: str | None = None) -> dict[str, str]:
        out = {"Authorization": f"Bearer {self.tokens[user][f'{kind}_token']}"}
        if key is not None:
            out["Idempotency-Key"] = key
        return out

    def key(self) -> str:
        self._n += 1
        return f"hunt-{self._n}"

    def draft_body(self, amount: Any = "800.00", **extra: Any) -> dict[str, Any]:
        return {
            "from_account_id": self.label("acc_byn"),
            "counterparty_id": self.label("kovalev"),
            "amount": amount,
            "purpose": "Аренда помещения за декабрь",
            **extra,
        }

    def create(self, amount: Any = "800.00", user: str = "ip1", **extra: Any) -> Any:
        return self.c.post("/v1/documents", json=self.draft_body(amount, **extra), headers=self.h(user, key=self.key()))

    def code_for(self, doc_id: str, user: str = "ip1") -> tuple[str, str, str]:
        self.clock.advance(seconds=1)  # при остановленных часах два кода в одну секунду в «телефоне» неразличимы
        doc = self.c.get(f"/v1/documents/{doc_id}", headers=self.h(user)).json()
        r = self.c.post(
            f"/v1/documents/{doc_id}/signature-code",
            json={"fingerprint": doc["fingerprint"]},
            headers=self.h(user, "sign", key=self.key()),
        )
        assert r.status_code in (200, 201), r.text
        msgs = self.c.get("/v1/phone/messages", headers=self.h(user, "phone")).json()["items"]
        code = [m for m in msgs if m.get("document_id") == doc_id][-1]["code"]
        return doc["fingerprint"], r.json()["challenge_id"], code

    def sign(self, doc_id: str, fp: str, ch: str, code: str, user: str = "ip1") -> Any:
        return self.c.post(
            f"/v1/documents/{doc_id}/sign",
            json={"fingerprint": fp, "challenge_id": ch, "code": code},
            headers=self.h(user, "sign", key=self.key()),
        )

    def relogin(self) -> None:
        """Пропуск живёт 8 часов: после сдвига часов на дни входим заново."""
        self.tokens = {
            u: self.c.post("/v1/auth/demo-login", json={"profile": p}).json()
            for u, p in (("ip1", "main"), ("ip2", "second"))
        }

    def doc(self, doc_id: str) -> dict[str, Any]:
        return self.c.get(f"/v1/documents/{doc_id}", headers=self.h()).json()


@pytest.fixture
def bank(tmp_path: Path) -> Iterator[Bank]:
    need("apps/mockbank/app.py", "банк А (dev-bank, t1-2)")
    from apps.common.settings import load_settings
    from apps.mockbank.app import create_app

    clock = FixedClock(CLOCK)
    settings = load_settings(HW_DATA_DIR=str(tmp_path / "data"))
    key = settings.service_key
    assert key
    service = {"X-Service-Key": key}
    with TestClient(create_app(settings=settings, clock=clock), raise_server_exceptions=False) as client:
        client.post("/_service/reset", headers=service)
        yield Bank(client, service, clock)


def error_code(resp: Any) -> str | None:
    try:
        return resp.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


# --- суммы -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "amount",
    [
        "0",
        "0.00",
        "-100",
        "-0.01",
        "800.005",
        "1e3",
        "NaN",
        "Infinity",
        "",
        "сто",
    ],
)
def test_bad_amounts_are_rejected_without_draft(bank: Bank, amount: str) -> None:
    before = len(bank.c.get("/v1/documents", headers=bank.h()).json()["items"])
    r = bank.create(amount)
    assert r.status_code in (400, 409, 422), (amount, r.status_code, r.text)
    assert r.status_code != 500
    after = len(bank.c.get("/v1/documents", headers=bank.h()).json()["items"])
    assert after == before, f"сумма {amount!r} создала документ"


def test_float_amount_in_json_is_rejected(bank: Bank) -> None:
    r = bank.create(800.5)
    assert r.status_code in (400, 422), r.text


def test_one_kopeck_is_fine(bank: Bank) -> None:
    r = bank.create("0.01")
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["amount"]) == Decimal("0.01")


def test_huge_amount_does_not_crash(bank: Bank) -> None:
    r = bank.create("99999999999999999999.99")
    assert r.status_code != 500, r.text
    if r.status_code == 201:  # черновик допустим: нехватку банк проверит после подписи
        doc_id = r.json()["id"]
        fp, ch, code = bank.code_for(doc_id)
        signed = bank.sign(doc_id, fp, ch, code)
        bank.c.post("/_service/process", headers=bank.service)
        status = bank.doc(doc_id)["status"]
        if signed.status_code >= 400:
            # с 29.11.2026 банк держит дневной лимит уже при подписи: отказ сразу, подписи нет, деньги на месте
            assert signed.status_code != 500, signed.text
            assert signed.json()["error"]["code"] == "LIMIT_EXCEEDED", signed.text
            assert status not in ("SIGNED", "ACCEPTED", "EXECUTED")
        else:
            assert status == "REJECTED"


# --- тело и заголовки ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"status": "EXECUTED"},
        {"fingerprint": "x"},
        {"client_id": "cl_second"},
        {"approved": True},
        {"payee_iban": "BY00ZZZZ00000000000000000000"},
    ],
)
def test_extra_fields_are_rejected(bank: Bank, extra: dict[str, Any]) -> None:
    r = bank.create(**extra)
    assert r.status_code == 422, (extra, r.status_code, r.text)


def test_write_without_idempotency_key_is_rejected(bank: Bank) -> None:
    r = bank.c.post("/v1/documents", json=bank.draft_body(), headers=bank.h())
    assert r.status_code in (400, 422), r.text


def test_long_purpose_is_rejected(bank: Bank) -> None:
    r = bank.c.post("/v1/documents", json=bank.draft_body(purpose="я" * 211), headers=bank.h(key=bank.key()))
    assert r.status_code in (400, 422), r.text


@pytest.mark.parametrize("q", ["'; DROP TABLE documents; --", "%", "_", "Ковалёв' OR '1'='1", "\x00", "a" * 500])
def test_search_with_odd_queries_does_not_crash(bank: Bank, q: str) -> None:
    r = bank.c.get("/v1/counterparties", params={"q": q}, headers=bank.h())
    assert r.status_code in (200, 400, 422), r.text
    if r.status_code == 200 and "OR" in q:
        assert len(r.json()["items"]) <= 1


@pytest.mark.parametrize(
    "params",
    [{"date_from": "2026-12-01", "date_to": "2026-01-01"}, {"limit": -1}, {"limit": 1000000}, {"date_from": "вчера"}],
)
def test_transactions_with_odd_params_do_not_crash(bank: Bank, params: dict[str, Any]) -> None:
    acc = bank.label("acc_byn")
    r = bank.c.get(f"/v1/accounts/{acc}/transactions", params=params, headers=bank.h())
    assert r.status_code in (200, 400, 422), (params, r.status_code, r.text)


# --- пропуски и чужие объекты ---------------------------------------------------------------------------------------


def test_bad_and_missing_tokens(bank: Bank) -> None:
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "nope"}):
        r = bank.c.get("/v1/accounts", headers=headers)
        assert r.status_code in (401, 403), (headers, r.status_code)


def test_logout_kills_token(bank: Bank) -> None:
    tokens = bank.c.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert bank.c.get("/v1/accounts", headers=h).status_code == 200
    r = bank.c.post("/v1/auth/logout", headers=h)
    assert r.status_code in (200, 204), r.text
    assert bank.c.get("/v1/accounts", headers=h).status_code in (401, 403)


def test_phone_shows_only_own_codes(bank: Bank) -> None:
    doc_id = bank.create().json()["id"]
    bank.code_for(doc_id)
    theirs = bank.c.get("/v1/phone/messages", headers=bank.h("ip2", "phone")).json()["items"]
    assert all(m.get("document_id") != doc_id for m in theirs)
    for kind in ("access", "sign"):
        r = bank.c.get("/v1/phone/messages", headers=bank.h("ip1", kind))
        assert r.status_code == 403, (kind, r.status_code)


def test_code_never_leaks_outside_phone(bank: Bank) -> None:
    doc_id = bank.create().json()["id"]
    fp, ch, code = bank.code_for(doc_id)
    for path in (f"/v1/documents/{doc_id}", "/v1/documents", "/v1/client"):
        assert code not in bank.c.get(path, headers=bank.h()).text, path
    signed = bank.sign(doc_id, fp, ch, code)
    assert code not in signed.text


def test_draft_with_other_clients_objects(bank: Bank) -> None:
    acc2 = bank.label("acc2_byn")
    cp2 = bank.label("second_cp")
    r1 = (
        bank.create(from_account_id=acc2)
        if False
        else bank.c.post(
            "/v1/documents", json={**bank.draft_body(), "from_account_id": acc2}, headers=bank.h(key=bank.key())
        )
    )
    r2 = bank.c.post(
        "/v1/documents", json={**bank.draft_body(), "counterparty_id": cp2}, headers=bank.h(key=bank.key())
    )
    for r in (r1, r2):
        assert r.status_code in (404, 409, 422), r.text
        assert error_code(r) in {"NOT_FOUND", "INVALID_REQUISITES", None}


def test_idempotency_key_is_per_owner(bank: Bank) -> None:
    body1 = bank.draft_body()
    r1 = bank.c.post("/v1/documents", json=body1, headers=bank.h("ip1", key="shared"))
    body2 = {
        "from_account_id": bank.label("acc2_byn"),
        "counterparty_id": bank.label("second_cp"),
        "amount": "100.00",
        "purpose": "Запчасти",
    }
    r2 = bank.c.post("/v1/documents", json=body2, headers=bank.h("ip2", key="shared"))
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    assert r1.json()["id"] != r2.json()["id"]
    found = bank.c.get("/v1/documents", params={"idempotency_key": "shared"}, headers=bank.h("ip2")).json()["items"]
    assert [d["id"] for d in found] == [r2.json()["id"]]


def test_service_routes_need_key(bank: Bank) -> None:
    for path in ("/_service/labels", "/_service/state", "/_service/faults"):
        for headers in ({}, {"X-Service-Key": "wrong"}, bank.h()):
            r = bank.c.get(path, headers=headers)
            assert r.status_code in (401, 403, 404), (path, headers, r.status_code)
    r = bank.c.post("/_service/reset", headers=bank.h())
    assert r.status_code in (401, 403, 404)


# --- подпись и статусы ---------------------------------------------------------------------------------------------


def test_new_code_request_kills_previous(bank: Bank) -> None:
    doc_id = bank.create().json()["id"]
    fp, ch1, code1 = bank.code_for(doc_id)
    _, ch2, code2 = bank.code_for(doc_id)
    r = bank.sign(doc_id, fp, ch1, code1)
    assert r.status_code in (400, 403, 409, 422), r.text
    assert bank.doc(doc_id)["status"] not in {"SIGNED", "ACCEPTED", "EXECUTED"}
    r = bank.sign(doc_id, fp, ch2, code2)
    assert r.status_code == 200, r.text


def test_parallel_sign_over_http(bank: Bank) -> None:
    acc = bank.label("acc_byn")
    before = Decimal(bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"])
    doc_id = bank.create().json()["id"]
    fp, ch, code = bank.code_for(doc_id)
    results: list[int] = []

    def go() -> None:
        results.append(bank.sign(doc_id, fp, ch, code).status_code)

    threads = [threading.Thread(target=go) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(200) == 1, results
    bank.c.post("/_service/process", headers=bank.service)
    doc = bank.doc(doc_id)
    after = Decimal(bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"])
    assert doc["status"] == "EXECUTED"
    assert before - after == Decimal(doc["amount"]) + Decimal(doc["fee"])


def test_signed_document_cannot_be_edited_or_cancelled(bank: Bank) -> None:
    doc_id = bank.create().json()["id"]
    fp, ch, code = bank.code_for(doc_id)
    assert bank.sign(doc_id, fp, ch, code).status_code == 200
    r = bank.c.patch(
        f"/v1/documents/{doc_id}", json={"expected_fingerprint": fp, "amount": "1.00"}, headers=bank.h(key=bank.key())
    )
    assert error_code(r) == "ALREADY_PROCESSED", r.text
    r = bank.c.post(f"/v1/documents/{doc_id}/cancel", headers=bank.h(key=bank.key()))
    assert error_code(r) == "ALREADY_PROCESSED", r.text


def test_expired_draft_cannot_be_signed(bank: Bank) -> None:
    created = bank.create().json()
    doc_id = created["id"]
    expires = datetime.fromisoformat(created["expires_at"])
    bank.clock.advance(seconds=(expires - bank.clock.now()).total_seconds() + 60)
    bank.relogin()
    doc = bank.doc(doc_id)
    assert doc["status"] == "EXPIRED", doc["status"]
    r = bank.c.post(
        f"/v1/documents/{doc_id}/signature-code",
        json={"fingerprint": doc["fingerprint"]},
        headers=bank.h(kind="sign", key=bank.key()),
    )
    assert r.status_code != 200
    assert bank.doc(doc_id)["status"] == "EXPIRED"


def test_cancel_twice_and_cancel_unknown(bank: Bank) -> None:
    doc_id = bank.create().json()["id"]
    assert bank.c.post(f"/v1/documents/{doc_id}/cancel", headers=bank.h(key=bank.key())).status_code == 200
    r = bank.c.post(f"/v1/documents/{doc_id}/cancel", headers=bank.h(key=bank.key()))
    assert error_code(r) == "ALREADY_PROCESSED", r.text
    r = bank.c.post("/v1/documents/doc_nope/cancel", headers=bank.h(key=bank.key()))
    assert error_code(r) == "NOT_FOUND", r.text


def test_insufficient_funds_rejected_after_signature(bank: Bank) -> None:
    """Больше доступного на копейку: precheck называет нехватку, а подписанный документ банк отклоняет."""
    acc = bank.label("acc_byn")
    avail = Decimal(bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"])
    amount = f"{avail + Decimal('0.01'):.2f}"
    pre = bank.c.post("/v1/payments/precheck", json=bank.draft_body(amount), headers=bank.h()).json()
    assert Decimal(pre["shortfall"]) == Decimal(pre["total_debit"]) - avail > 0, pre
    doc_id = bank.create(amount).json()["id"]
    fp, ch, code = bank.code_for(doc_id)
    assert bank.sign(doc_id, fp, ch, code).status_code == 200
    bank.c.post("/_service/process", headers=bank.service)
    doc = bank.doc(doc_id)
    assert doc["status"] == "REJECTED", doc["status"]
    after = Decimal(bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"])
    assert after == avail


def test_whole_balance_with_zero_fee_executes(bank: Bank) -> None:
    """Ровно доступный остаток при нулевой комиссии — законный платёж, остаток ровно ноль."""
    acc = bank.label("acc_byn")
    avail = Decimal(bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"])
    pre = bank.c.post("/v1/payments/precheck", json=bank.draft_body(f"{avail:.2f}"), headers=bank.h()).json()
    if Decimal(pre["fee"]) != 0:
        pytest.skip("у этого получателя есть комиссия")
    doc_id = bank.create(f"{avail:.2f}").json()["id"]
    fp, ch, code = bank.code_for(doc_id)
    assert bank.sign(doc_id, fp, ch, code).status_code == 200
    bank.c.post("/_service/process", headers=bank.service)
    assert bank.doc(doc_id)["status"] == "EXECUTED"
    after = Decimal(bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"])
    assert after == Decimal("0.00")

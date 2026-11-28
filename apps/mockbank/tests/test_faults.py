"""Пульт сбоев банка А (задача t2-4): отказы по заказу неотличимы от настоящих, «один раз» и «постоянно»,
задержка с записью и без, неизвестный статус, проверка комплаенса, «подменить черновик», журнал."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.common.bank import ERROR_DETAILS, HTTP_STATUS, BankErrorCode
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app
from apps.mockbank.tests.conftest import NOW, SERVICE_KEY, Bank, Login, key

pytestmark = pytest.mark.e2e
BODY = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "800.00",
        "purpose": "Аренда помещения за декабрь 2026"}  # fmt: skip


def err(r) -> dict:
    body = r.json()
    assert "error" in body, body
    return body["error"]


def contract_details(e: dict) -> None:
    """У отказа по пульту те же обязательные details, что у настоящего."""
    required = ERROR_DETAILS[BankErrorCode(e["code"])]
    assert set(required) <= set(e["details"]), (e["code"], e["details"])


def fault(bank: Bank, type_: str, **kw) -> dict:
    r = bank.http.post("/_service/faults", json={"type": type_, **kw}, headers=bank.svc)
    assert r.status_code == 201, r.text
    return r.json()


def create(bank: Bank, who: Login, body: dict | None = None, idem: str | None = None):
    headers = {**who.a, **({"Idempotency-Key": idem} if idem else key())}
    return bank.http.post("/v1/documents", json=body or BODY, headers=headers)


def sign_and_process(bank: Bank, who: Login, doc: dict) -> dict:
    ch = bank.request_code(who, doc)
    r = bank.sign(who, doc, ch, bank.last_code(who))
    assert r.status_code == 200, r.text
    bank.http.post("/_service/process", headers=bank.svc)
    return bank.get_doc(who, doc["id"])


# --- отказы при создании черновика: код и details как у настоящих ---------------------------------------------------
@pytest.mark.parametrize(("type_", "code"), [
    ("insufficient_funds", "INSUFFICIENT_FUNDS"),
    ("invalid_requisites", "INVALID_REQUISITES"),
    ("account_blocked", "ACCOUNT_BLOCKED"),
    ("limit_exceeded", "LIMIT_EXCEEDED"),
])  # fmt: skip
def test_draft_faults_give_contract_errors(bank: Bank, type_: str, code: str) -> None:
    who = bank.login()
    fault(bank, type_)
    r = create(bank, who)
    e = err(r)
    assert e["code"] == code and r.status_code == HTTP_STATUS[BankErrorCode(code)]
    contract_details(e)
    if code == "INSUFFICIENT_FUNDS":
        assert e["details"]["required"] == "800.00" and e["details"]["available"] == "550.00"
    if code == "ACCOUNT_BLOCKED":
        assert e["details"]["account_id"] == "acc_main_byn"
    if code == "LIMIT_EXCEEDED":
        assert e["details"]["limit"] == "30000.00" and e["details"]["limit_kind"] == "daily"
    # «один раз»: следующий запрос проходит
    assert create(bank, who).status_code == 201


def test_custom_message_and_reason(bank: Bank) -> None:
    who = bank.login()
    fault(bank, "invalid_requisites", params={"message": "Банк получателя не принимает платежи", "reason": "format",
                                               "field": "payee.bic"})  # fmt: skip
    e = err(create(bank, who))
    assert e["message"] == "Банк получателя не принимает платежи" and e["field"] == "payee.bic"
    assert e["details"]["reason"] == "format"


def test_precheck_shows_fault_as_numbers(bank: Bank) -> None:
    who = bank.login()
    fault(bank, "insufficient_funds", params={"shortfall": "100.00"})
    pre = bank.http.post("/v1/payments/precheck", json=BODY, headers=who.a).json()
    assert pre["shortfall"] == "100.00" and pre["available"] == "700.00"
    fault(bank, "account_blocked")
    assert bank.http.post("/v1/payments/precheck", json=BODY, headers=who.a).json()["account_status"] == "blocked"
    fault(bank, "limit_exceeded")
    limits = bank.http.post("/v1/payments/precheck", json=BODY, headers=who.a).json()["limits"]
    assert any(x["kind"] == "daily" and not x["ok"] for x in limits)
    # все три «один раз» израсходованы
    pre = bank.http.post("/v1/payments/precheck", json=BODY, headers=who.a).json()
    assert pre["shortfall"] == "0.00" and pre["account_status"] == "active"


def test_once_and_always(bank: Bank) -> None:
    who = bank.login()
    f = fault(bank, "unavailable", mode="always", operation="list_accounts")
    for _ in range(3):
        r = bank.http.get("/v1/accounts", headers=who.a)
        assert r.status_code == 503 and err(r)["code"] == "BANK_UNAVAILABLE" and r.headers["Retry-After"] == "5"
    assert bank.http.get("/v1/client", headers=who.a).status_code == 200  # другая операция работает
    state = bank.http.get("/_service/faults", headers=bank.svc).json()["items"]
    assert state[0]["fired"] == 3
    assert bank.http.delete(f"/_service/faults/{f['id']}", headers=bank.svc).json()["removed"] == 1
    assert bank.http.get("/v1/accounts", headers=who.a).status_code == 200
    fault(bank, "unavailable")
    assert bank.http.get("/v1/client", headers=who.a).status_code == 503
    assert bank.http.get("/v1/client", headers=who.a).status_code == 200


def test_client_filter(bank: Bank) -> None:
    main, second = bank.login("main"), bank.login("second")
    fault(bank, "unavailable", mode="always", client="second")
    assert bank.http.get("/v1/accounts", headers=main.a).status_code == 200
    assert bank.http.get("/v1/accounts", headers=second.a).status_code == 503
    assert bank.http.delete("/_service/faults", headers=bank.svc).json()["removed"] == 1


def test_bad_fault_request(bank: Bank) -> None:
    r = bank.http.post("/_service/faults", json={"type": "meteor"}, headers=bank.svc)
    assert r.status_code == 422 and err(r)["code"] == "INVALID_REQUISITES"
    r = bank.http.post("/_service/faults", json={"type": "delay", "at": "draft"}, headers=bank.svc)
    assert r.status_code == 422
    r = bank.http.post("/_service/faults", json={"type": "unavailable", "mode": "twice"}, headers=bank.svc)
    assert r.status_code == 422


# --- отказы после подписи ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(("type_", "code"), [
    ("insufficient_funds", "INSUFFICIENT_FUNDS"),
    ("invalid_requisites", "INVALID_REQUISITES"),
    ("account_blocked", "ACCOUNT_BLOCKED"),
    ("limit_exceeded", "LIMIT_EXCEEDED"),
])  # fmt: skip
def test_processing_faults_reject_signed_document(bank: Bank, type_: str, code: str) -> None:
    who = bank.login()
    doc = bank.draft(who)
    fault(bank, type_, at="processing")
    final = sign_and_process(bank, who, doc)
    assert final["status"] == "REJECTED" and final["reject_reason"]["code"] == code
    contract_details({"code": code, "details": final["reject_reason"]["details"]})
    assert final["status_history"][-1]["reason_code"] == code
    bal = bank.http.get("/v1/accounts/acc_main_byn/balance", headers=who.a).json()
    assert bal["balance"] == "4870.40" and bal["available"] == "4870.40"  # деньги не ушли, резерв снят


def test_compliance_hold_waits_for_decision(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    fault(bank, "compliance_hold", at="processing")
    held = sign_and_process(bank, who, doc)
    assert held["status"] == "ACCEPTED" and held["details"]["hold"]["code"] == "COMPLIANCE_HOLD"
    bank.advance(60)
    bank.http.post("/_service/process", headers=bank.svc)
    assert bank.get_doc(who, doc["id"])["status"] == "ACCEPTED"  # стоит, пока не решат
    assert bank.http.get("/v1/accounts/acc_main_byn/balance", headers=who.a).json()["available"] == "4070.40"
    state = bank.http.get("/_service/state", headers=bank.svc).json()
    assert [d["id"] for d in state["on_hold"]] == [doc["id"]]
    r = bank.http.post(f"/_service/documents/{doc['id']}/hold", json={"action": "release"}, headers=bank.svc)
    assert r.status_code == 200
    bank.http.post("/_service/process", headers=bank.svc)
    done = bank.get_doc(who, doc["id"])
    assert done["status"] == "EXECUTED" and "hold" not in done["details"]


def test_compliance_hold_reject(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    fault(bank, "compliance_hold", at="processing")
    sign_and_process(bank, who, doc)
    r = bank.http.post(f"/_service/documents/{doc['id']}/hold", json={"action": "reject"}, headers=bank.svc)
    assert r.status_code == 200
    rej = bank.get_doc(who, doc["id"])
    assert rej["status"] == "REJECTED" and rej["reject_reason"]["code"] == "COMPLIANCE_HOLD"
    assert rej["reject_reason"]["details"]["document_id"] == doc["id"]
    r = bank.http.post(f"/_service/documents/{doc['id']}/hold", json={"action": "release"}, headers=bank.svc)
    assert err(r)["code"] == "ALREADY_PROCESSED"


# --- задержка, недоступность, неизвестный статус ---------------------------------------------------------------------
def test_delay_with_commit_creates_document_found_by_key(bank: Bank) -> None:
    who = bank.login()
    fault(bank, "delay", operation="create_payment_draft", params={"delay_ms": 30, "commit": True})
    r = create(bank, who, idem="slow-1")
    assert r.status_code == 201  # ответ пришёл поздно, но документ создан
    found = bank.http.get("/v1/documents", params={"idempotency_key": "slow-1"}, headers=who.a).json()["items"]
    assert [d["id"] for d in found] == [r.json()["id"]]


def test_delay_without_commit_creates_nothing(bank: Bank) -> None:
    who = bank.login()
    fault(bank, "delay", operation="create_payment_draft", params={"delay_ms": 30})
    r = create(bank, who, idem="slow-2")
    assert r.status_code == 503 and err(r)["code"] == "BANK_UNAVAILABLE"
    assert bank.http.get("/v1/documents", params={"idempotency_key": "slow-2"}, headers=who.a).json()["items"] == []
    assert create(bank, who, idem="slow-2").status_code == 201  # повтор с тем же ключом создаёт один документ


def test_delay_on_read_returns_data(bank: Bank) -> None:
    who = bank.login()
    fault(bank, "delay", params={"delay_ms": 30})
    assert bank.http.get("/v1/accounts", headers=who.a).status_code == 200


def test_status_unknown_stops_processing(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    assert bank.sign(who, doc, ch, bank.last_code(who)).status_code == 200
    f = fault(bank, "status_unknown", mode="always")
    bank.advance(10)
    r = bank.http.get(f"/v1/documents/{doc['id']}", headers=who.a)
    assert r.status_code == 504 and err(r)["code"] == "STATUS_UNKNOWN"
    assert err(bank.http.get("/v1/documents", headers=who.s))["code"] == "STATUS_UNKNOWN"
    bank.http.post("/_service/process", headers=bank.svc)
    assert next(d for d in bank.core.data.documents if d.id == doc["id"]).status == "SIGNED"  # стоит на месте
    bank.http.delete(f"/_service/faults/{f['id']}", headers=bank.svc)
    assert bank.get_doc(who, doc["id"])["status"] == "ACCEPTED"  # обработка пошла дальше по шагам
    bank.advance(2)
    assert bank.get_doc(who, doc["id"])["status"] == "EXECUTED"


# --- «подменить черновик» ---------------------------------------------------------------------------------------
@pytest.mark.security
def test_tamper_amount_breaks_signature(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    code = bank.last_code(who)
    r = bank.http.post(f"/_service/documents/{doc['id']}/tamper", json={"amount": "8000.00"}, headers=bank.svc)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["old_value"] == "800.00" and t["new_value"] == "8000.00" and t["number"] == doc["number"]
    shown = bank.get_doc(who, doc["id"])
    assert shown["amount"] == "8000.00" and shown["fingerprint"] == t["fingerprint"] != doc["fingerprint"]
    assert shown["status"] == "AWAITING_SIGNATURE"
    e = err(bank.sign(who, doc, ch, code))  # человек видел старое и вводит верный код
    assert e["code"] == "SIGNATURE_INVALID" and e["details"]["reason"] == "fingerprint_changed"
    e = err(bank.sign(who, shown, ch, code))  # даже с новым отпечатком старый код выдан на старое содержимое
    assert e["code"] == "SIGNATURE_INVALID" and e["details"]["reason"] == "fingerprint_changed"
    assert bank.get_doc(who, doc["id"])["status"] == "AWAITING_SIGNATURE"


@pytest.mark.security
def test_tamper_payee_iban(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    code = bank.last_code(who)
    from apps.mockbank.requisites import make_iban

    iban = make_iban("XZOR", "3013", "0000000000006666")
    r = bank.http.post(f"/_service/documents/{doc['id']}/tamper", json={"payee_iban": iban}, headers=bank.svc)
    assert r.json()["new_value"] == iban
    assert bank.get_doc(who, doc["id"])["payee"]["iban"] == iban
    assert err(bank.sign(who, doc, ch, code))["details"]["reason"] == "fingerprint_changed"
    bad = bank.http.post(f"/_service/documents/{doc['id']}/tamper", json={"payee_iban": "BY00XXXX"},
                         headers=bank.svc)  # fmt: skip
    assert bad.status_code == 422


def test_tamper_only_drafts(bank: Bank) -> None:
    executed = bank.core.data.label("@doc_executed")
    r = bank.http.post(f"/_service/documents/{executed}/tamper", json={"amount": "1.00"}, headers=bank.svc)
    assert err(r)["code"] == "ALREADY_PROCESSED"
    r = bank.http.post("/_service/documents/doc_nope/tamper", json={"amount": "1.00"}, headers=bank.svc)
    assert r.status_code == 404


# --- закрытость и журнал ------------------------------------------------------------------------------------------
@pytest.mark.security
def test_fault_panel_closed_without_key(tmp_path: Path) -> None:
    settings = load_settings(HW_BANK_SERVICE_KEY=None, HW_DATA_DIR=str(tmp_path))
    app = create_app(settings, FixedClock(NOW), db_path=":memory:")
    paths = [("get", "/_service/faults"), ("post", "/_service/faults"), ("delete", "/_service/faults"),
             ("get", "/_service/state"), ("post", "/_service/documents/x/hold"),
             ("post", "/_service/documents/x/tamper"), ("post", "/_service/process")]  # fmt: skip
    with TestClient(app) as http:
        for method, path in paths:
            for headers in ({}, {"X-Service-Key": SERVICE_KEY}):
                r = getattr(http, method)(path, headers=headers)
                assert r.status_code == 404, (method, path)


@pytest.mark.security
def test_fault_panel_wrong_key(bank: Bank) -> None:
    for method, path in (("get", "/_service/state"), ("post", "/_service/documents/x/tamper")):
        r = getattr(bank.http, method)(path, headers={"X-Service-Key": "wrong"})
        assert r.status_code == 403 and err(r)["code"] == "ACCESS_DENIED"


def test_fired_fault_written_to_journal_with_trace(tmp_path: Path) -> None:
    app = create_app(load_settings(), FixedClock(NOW), db_path=tmp_path / "bank.sqlite", service_key=SERVICE_KEY)
    with TestClient(app) as http:
        bank = Bank(http, app.state.core.clock)
        who = bank.login()
        fault(bank, "insufficient_funds")
        r = http.post("/v1/documents", json=BODY, headers={**who.a, **key(), "X-Trace-Id": "tr-fault-1"})
        assert r.headers["X-Trace-Id"] == "tr-fault-1"
    lines = [json.loads(x) for x in (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()]
    rec = next(x for x in lines if x["trace_id"] == "tr-fault-1")
    assert rec["code"] == "INSUFFICIENT_FUNDS" and rec["faults"][0]["type"] == "insufficient_funds"
    assert rec["status"] == 422
    text = (tmp_path / "journal.jsonl").read_text(encoding="utf-8")
    assert who.access not in text and "BY" not in text  # пропусков и счетов в журнале нет

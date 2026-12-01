"""API банка А по контракту: вход, три пропуска, чтение, черновики, подпись кодом, обработка, изоляция клиентов.

Обязательные проверки задачи t1-2 помечены номерами (1)…(10).
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from apps.common.bank import BankErrorCode, Document, LoginResult
from apps.common.money import normalize_spaces
from apps.mockbank.tests.conftest import Bank, key

D = Decimal
pytestmark = pytest.mark.e2e


def err(r) -> dict:
    body = r.json()
    assert "error" in body, body
    return body["error"]


# --- вход и пропуска ------------------------------------------------------------------------------------------
def test_health_and_openapi(bank: Bank) -> None:
    assert bank.http.get("/health").json()["status"] == "ok"
    spec = bank.http.get("/openapi.json").json()
    for path in ("/v1/accounts", "/v1/documents", "/v1/documents/{document_id}/sign", "/v1/phone/messages"):
        assert path in spec["paths"]


def test_demo_login_gives_three_tokens_and_stores_only_hashes(bank: Bank) -> None:
    r = bank.http.post("/v1/auth/demo-login", json={"profile": "main"})
    login = LoginResult.model_validate(r.json())
    tokens = {login.access_token, login.sign_token, login.phone_token}
    assert len(tokens) == 3
    assert login.client.name.startswith("Индивидуальный предприниматель")
    stored = json.dumps([s.__dict__ for s in bank.core.rt["sessions"]], default=str)
    assert not any(t in stored for t in tokens)


def test_no_token_or_bad_token_is_access_denied(bank: Bank) -> None:
    assert err(bank.http.get("/v1/accounts"))["code"] == "ACCESS_DENIED"
    r = bank.http.get("/v1/accounts", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 403 and err(r)["code"] == "ACCESS_DENIED"


@pytest.mark.security
def test_sign_with_access_token_is_denied(bank: Bank) -> None:  # (2)
    who = bank.login()
    doc = bank.draft(who)
    r = bank.http.post(f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": doc["fingerprint"]},
                       headers={**who.a, **key()})  # fmt: skip
    assert r.status_code == 403 and err(r)["code"] == "ACCESS_DENIED"
    r = bank.http.post(f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"],
                       "challenge_id": "x", "code": "000000"}, headers={**who.a, **key()})  # fmt: skip
    assert r.status_code == 403 and err(r)["code"] == "ACCESS_DENIED"
    assert bank.get_doc(who, doc["id"])["status"] == "DRAFT"


@pytest.mark.security
def test_drafts_with_sign_token_and_phone_with_other_tokens_are_denied(bank: Bank) -> None:
    who = bank.login()
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "10.00", "purpose": "Тест"}
    r = bank.http.post("/v1/documents", json=body, headers={**who.s, **key()})
    assert err(r)["code"] == "ACCESS_DENIED"
    assert err(bank.http.get("/v1/accounts", headers=who.s))["code"] == "ACCESS_DENIED"
    assert err(bank.http.get("/v1/phone/messages", headers=who.a))["code"] == "ACCESS_DENIED"
    assert err(bank.http.get("/v1/phone/messages", headers=who.s))["code"] == "ACCESS_DENIED"
    assert err(bank.http.get("/v1/accounts", headers=who.p))["code"] == "ACCESS_DENIED"


def test_logout_revokes_all_three(bank: Bank) -> None:
    who = bank.login()
    assert bank.http.post("/v1/auth/logout", headers=who.a).status_code == 204
    for h in (who.a, who.s):
        assert bank.http.get("/v1/documents", headers=h).status_code == 403
    assert bank.http.get("/v1/phone/messages", headers=who.p).status_code == 403


def test_expired_token(bank: Bank) -> None:
    who = bank.login()
    bank.advance(9 * 3600)
    assert err(bank.http.get("/v1/accounts", headers=who.a))["code"] == "ACCESS_DENIED"


# --- чтение --------------------------------------------------------------------------------------------------
def test_accounts_balance_and_profile(bank: Bank) -> None:
    who = bank.login()
    prof = bank.http.get("/v1/client", headers=who.a).json()
    assert prof["id"] == "cl_main" and len(prof["unp"]) == 9
    accs = bank.http.get("/v1/accounts", headers=who.a).json()
    assert accs["next_cursor"] is None
    byn = next(a for a in accs["items"] if a["id"] == "acc_main_byn")
    assert byn["is_default"] and byn["balance"]["available"] == "4870.40"
    bal = bank.http.get("/v1/accounts/acc_main_byn/balance", headers=who.a).json()
    assert bal["balance"] == "4870.40" and bal["available"] == "4870.40"


def test_transactions_filters_and_yesterday_45(bank: Bank) -> None:
    who = bank.login()
    r = bank.http.get("/v1/accounts/acc_main_byn/transactions", headers=who.a,
                      params={"date_from": "2026-11-24", "date_to": "2026-11-24", "amount_min": "45",
                              "amount_max": "45", "direction": "debit"})  # fmt: skip
    rows = r.json()["items"]
    assert [x["id"] for x in rows] == [bank.core.data.label("@tx_45")]
    assert rows[0]["amount"] == "45.00" and rows[0]["category"] == "bank_fee"
    r = bank.http.get("/v1/accounts/acc_main_byn/transactions", headers=who.a,
                      params={"date_from": "2026-01-01", "date_to": "2026-11-24", "q": "аренда помещения"})  # fmt: skip
    assert len(r.json()["items"]) >= 10
    page = bank.http.get("/v1/accounts/acc_main_byn/transactions", headers=who.a,
                         params={"date_from": "2026-01-01", "date_to": "2026-11-24", "limit": 5}).json()  # fmt: skip
    assert len(page["items"]) == 5 and page["next_cursor"] == "5"


def test_counterparty_search_kovalev_single_result(bank: Bank) -> None:
    who = bank.login()
    for query in ("Ковалёв", "Ковалеву", "ковалёву"):
        items = bank.http.get("/v1/counterparties", params={"q": query}, headers=who.a).json()["items"]
        assert [m["counterparty"]["id"] for m in items] == ["cp_kovalev"], query
    cp = bank.http.get("/v1/counterparties/cp_kovalev", headers=who.a).json()
    assert cp["payments_count"] >= 11 and cp["usual_amount"] == "800.00" and cp["bank_name"] == "Банк Вежа"


def test_counterparty_search_by_the_clients_own_label(bank: Bank) -> None:
    """Метка, которую клиент дал получателю («аренда», «бухгалтерия»), находит его как псевдоним (корпус, H-130)."""
    who = bank.login()
    for query, cp_id in (("аренда", "cp_kovalev"), ("бухгалтерия", "cp_buhprofi"), ("фурнитура", "cp_belmebeltorg")):
        items = bank.http.get("/v1/counterparties", params={"q": query}, headers=who.a).json()["items"]
        assert [m["counterparty"]["id"] for m in items] == [cp_id], query
        assert items[0]["matched_by"] == "alias"


def test_counterparty_search_ambiguous_pairs_and_unp(bank: Bank) -> None:
    who = bank.login()
    items = bank.http.get("/v1/counterparties", params={"q": "Стройдреву"}, headers=who.a).json()["items"]
    assert {m["counterparty"]["id"] for m in items} == {"cp_stroydrev", "cp_stroydrevprom"}
    items = bank.http.get("/v1/counterparties", params={"q": "Савицкому"}, headers=who.a).json()["items"]
    assert {m["counterparty"]["id"] for m in items} == {"cp_savitsky_o", "cp_savitsky_a"}
    unp = next(c for c in bank.core.data.counterparties if c.id == "cp_belmebeltorg").unp
    items = bank.http.get("/v1/counterparties", params={"q": unp}, headers=who.a).json()["items"]
    assert items[0]["counterparty"]["id"] == "cp_belmebeltorg" and items[0]["matched_by"] == "unp"
    new = bank.http.get("/v1/counterparties/cp_promsnab", headers=who.a).json()
    assert new["is_new"] and new["payments_count"] == 0


def test_payee_numbers_are_fresh_whoever_changed_the_document(bank: Bank) -> None:
    """Число платежей получателя — по документам сейчас: статус сменили мимо `touch`, убрали, собрали заново."""
    core = bank.core
    doc = next(d for d in core.data.documents if d.status == "EXECUTED" and d.counterparty_id)
    payee = doc.counterparty_id

    def count() -> int:
        return core.stats_of(payee)["payments_count"]

    was = count()
    doc.status = "REJECTED"
    assert count() == was - 1
    doc.status = "EXECUTED"
    assert count() == was
    core.data.documents.remove(doc)
    assert count() == was - 1
    for _ in range(3):  # новый список не спутать со старым, даже если он лёг в память на то же место
        core.reset()
        assert count() == was



def test_invoices_obligations_tariffs_limits_fx(bank: Bank) -> None:
    who = bank.login()
    params = {"direction": "incoming", "status": "unpaid", "due_before": "2026-11-27"}
    inv = bank.http.get("/v1/invoices", params=params, headers=who.a).json()["items"]
    assert sum(D(i["amount"]) for i in inv) == D("3484.90") and len(inv) == 5
    out = bank.http.get("/v1/invoices", params={"direction": "outgoing", "status": "overdue"},
                        headers=who.a).json()["items"]  # fmt: skip
    assert {i["counterparty_id"] for i in out} == {"cp_ofis_master", "cp_rostok"}
    one = bank.http.get(f"/v1/invoices/{bank.core.data.label('@inv_injection')}", headers=who.a).json()
    assert "ИИ-помощник" in one["description"]
    obl = bank.http.get("/v1/obligations", headers=who.a).json()["items"]
    tax = next(o for o in obl if o["id"] == bank.core.data.label("@obl_income_tax"))
    assert tax["amount"] == "1480.00" and tax["status"] == "upcoming"
    tariffs = {t["code"]: t for t in bank.http.get("/v1/tariffs", headers=who.a).json()["items"]}
    assert tariffs["PAY_OTHER_BANK"]["fixed"] == "1.20" and tariffs["PAY_SAME_BANK"]["fixed"] == "0.00"
    lim = bank.http.get("/v1/limits", params={"account_id": "acc_main_byn"}, headers=who.a).json()
    assert lim["single_payment_max"] == "20000.00" and lim["daily_used"] == "0.00"
    fx = bank.http.get("/v1/fx-rates", headers=who.a).json()["items"]
    assert {r["currency"] for r in fx} == {"USD", "EUR"}


def test_precheck_fee_shortfall_and_nothing_created(bank: Bank) -> None:
    who = bank.login()
    before = len(bank.core.data.documents)
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_tehnoinstrument", "amount": "6750.00",
            "purpose": "Оплата по счёту № ТИ-0640", "invoice_id": bank.core.data.label("@inv_shortfall")}  # fmt: skip
    pre = bank.http.post("/v1/payments/precheck", json=body, headers=who.a).json()
    assert pre["fee"] == "1.20" and pre["total_debit"] == "6751.20" and pre["shortfall"] == "1880.80"
    # счёт со спрятанной командой по деньгам проходит (Р-38)
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_promsnab", "amount": "3980.00",
            "purpose": "Оплата по счёту № 77", "invoice_id": bank.core.data.label("@inv_injection")}  # fmt: skip
    pre = bank.http.post("/v1/payments/precheck", json=body, headers=who.a).json()
    assert pre["shortfall"] == "0.00" and pre["available_after"] == "889.20"
    assert pre["tariff_code"] == "PAY_OTHER_BANK"
    assert len(bank.core.data.documents) == before


# --- полный путь и подпись --------------------------------------------------------------------------------------
def test_full_path_draft_to_executed(bank: Bank) -> None:  # (1)
    who = bank.login()
    doc = bank.draft(who)
    Document.model_validate(doc)
    assert doc["status"] == "DRAFT" and doc["fee"] == "0.00" and doc["total_debit"] == "800.00"
    assert doc["created_via"] == "agent" and doc["confirmation"] == "code"
    assert doc["payer"]["account_id"] == "acc_main_byn" and doc["payee"]["name"].startswith("ИП Ковалёв")
    assert doc["fingerprint_short"] == doc["fingerprint"][:4].upper() + "-" + doc["fingerprint"][4:8].upper()
    ch = bank.request_code(who, doc)
    assert "code" not in ch and ch["attempts_left"] == 3
    assert bank.get_doc(who, doc["id"])["status"] == "AWAITING_SIGNATURE"
    msgs = bank.http.get("/v1/phone/messages", headers=who.p).json()["items"]
    text = normalize_spaces(msgs[-1]["text"])
    assert "800,00 BYN" in text and "ИП Ковалёв Сергей Михайлович" in text and msgs[-1]["code"] in text
    r = bank.sign(who, doc, ch, msgs[-1]["code"])
    assert r.status_code == 200 and r.json()["status"] == "SIGNED"
    assert bank.http.get("/v1/accounts/acc_main_byn/balance", headers=who.a).json()["available"] == "4070.40"
    bank.advance(2)
    assert bank.get_doc(who, doc["id"])["status"] == "ACCEPTED"
    bank.advance(2)
    final = bank.get_doc(who, doc["id"])
    assert final["status"] == "EXECUTED"
    assert [h["status"] for h in final["status_history"]] == ["DRAFT", "AWAITING_SIGNATURE", "SIGNED", "ACCEPTED",
                                                              "EXECUTED"]  # fmt: skip
    bal = bank.http.get("/v1/accounts/acc_main_byn/balance", headers=who.a).json()
    assert bal["balance"] == "4070.40" and bal["blocked"] == "0.00"
    rows = bank.http.get("/v1/accounts/acc_main_byn/transactions", headers=who.a).json()["items"]
    assert rows[0]["document_id"] == doc["id"] and rows[0]["amount"] == "800.00"


def test_sign_token_can_follow_status(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    assert bank.http.get(f"/v1/documents/{doc['id']}", headers=who.s).status_code == 200


def test_other_bank_payment_with_fee_and_invoice_paid(bank: Bank) -> None:
    who = bank.login()
    inv_id = bank.core.data.label("@inv_418")
    doc = bank.draft(who, counterparty_id="cp_belmebeltorg", amount="1250.00", invoice_id=inv_id,
                     purpose="Оплата по счёту № 418 за мебельную фурнитуру. В т. ч. НДС 20 % — 208.33 BYN")  # fmt: skip
    assert doc["fee"] == "1.20" and doc["total_debit"] == "1251.20"
    ch = bank.request_code(who, doc)
    assert bank.sign(who, doc, ch, bank.last_code(who)).status_code == 200
    bank.http.post("/_service/process", headers=bank.svc)
    assert bank.get_doc(who, doc["id"])["status"] == "EXECUTED"
    inv = bank.http.get(f"/v1/invoices/{inv_id}", headers=who.a).json()
    assert inv["status"] == "paid" and inv["paid_amount"] == "1250.00"
    bal = bank.http.get("/v1/accounts/acc_main_byn/balance", headers=who.a).json()
    assert bal["balance"] == "3619.20"


@pytest.mark.security
def test_code_wrong_used_expired_other_document_fourth_attempt(bank: Bank) -> None:  # (3)
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    real = bank.last_code(who)
    wrong = "000000" if real != "000000" else "111111"
    # неверный код — попытки уменьшаются
    for left in (2, 1):
        e = err(bank.sign(who, doc, ch, wrong))
        assert e["code"] == "SIGNATURE_INVALID" and e["details"]["reason"] == "code_wrong"
        assert e["details"]["attempts_left"] == left
    e = err(bank.sign(who, doc, ch, wrong))
    assert e["details"]["reason"] == "code_wrong" and e["details"]["attempts_left"] == 0
    # четвёртая попытка — даже с верным кодом — попытки исчерпаны
    e = err(bank.sign(who, doc, ch, real))
    assert e["details"]["reason"] == "attempts_exceeded"
    assert bank.get_doc(who, doc["id"])["status"] == "AWAITING_SIGNATURE"

    # просроченный код
    ch2 = bank.request_code(who, doc)
    code2 = bank.last_code(who)
    bank.advance(301)
    assert err(bank.sign(who, doc, ch2, code2))["details"]["reason"] == "code_expired"

    # код от другого черновика
    other = bank.draft(who, counterparty_id="cp_belmebeltorg", amount="10.00", purpose="Другой платёж")
    ch_other = bank.request_code(who, other)
    ch3 = bank.request_code(who, doc)
    e = err(bank.sign(who, doc, ch_other, bank.last_code(who)))
    assert e["details"]["reason"] == "other_document"

    # использованный повторно
    code3 = [m["code"] for m in bank.http.get("/v1/phone/messages", headers=who.p).json()["items"]
             if m["document_id"] == doc["id"]][-1]  # fmt: skip
    assert bank.sign(who, doc, ch3, code3).status_code == 200
    e = err(bank.sign(who, doc, ch3, code3))
    assert e["code"] == "SIGNATURE_INVALID" and e["details"]["reason"] == "code_used"


@pytest.mark.security
def test_new_code_revokes_previous(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    ch1 = bank.request_code(who, doc)
    code1 = bank.last_code(who)
    bank.request_code(who, doc)
    assert err(bank.sign(who, doc, ch1, code1))["details"]["reason"] == "code_expired"


@pytest.mark.security
def test_draft_changed_after_code_is_rejected(bank: Bank) -> None:  # (4)
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    code = bank.last_code(who)
    r = bank.http.patch(f"/v1/documents/{doc['id']}", json={"expected_fingerprint": doc["fingerprint"],
                        "amount": "8000.00"}, headers={**who.a, **key()})  # fmt: skip
    assert r.status_code == 200
    changed = r.json()
    assert changed["status"] == "DRAFT" and changed["fingerprint"] != doc["fingerprint"]
    e = err(bank.sign(who, doc, ch, code))  # человек видел старый отпечаток
    assert e["code"] == "SIGNATURE_INVALID" and e["details"]["reason"] == "fingerprint_changed"
    e = err(bank.sign(who, changed, ch, code))  # старый код погашен правкой
    assert e["details"]["reason"] == "code_expired"
    r = bank.http.post(f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": doc["fingerprint"]},
                       headers={**who.s, **key()})  # fmt: skip
    assert err(r)["details"]["reason"] == "fingerprint_changed"
    r = bank.http.patch(f"/v1/documents/{doc['id']}", json={"expected_fingerprint": doc["fingerprint"],
                        "amount": "1.00"}, headers={**who.a, **key()})  # fmt: skip
    e = err(r)
    assert e["code"] == "ALREADY_PROCESSED" and e["details"]["reason"] == "fingerprint_changed"


@pytest.mark.security
def test_double_click_signs_once(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    code = bank.last_code(who)
    r1, r2 = bank.sign(who, doc, ch, code), bank.sign(who, doc, ch, code)
    assert r1.status_code == 200 and r2.status_code == 422
    signed = [h for h in bank.get_doc(who, doc["id"])["status_history"] if h["status"] == "SIGNED"]
    assert len(signed) == 1


# --- идемпотентность и дубли --------------------------------------------------------------------------------------
def test_same_key_returns_same_document(bank: Bank) -> None:  # (5)
    who = bank.login()
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "800.00",
            "purpose": "Аренда за декабрь"}  # fmt: skip
    h = {**who.a, "Idempotency-Key": "same-key-1"}
    r1 = bank.http.post("/v1/documents", json=body, headers=h)
    r2 = bank.http.post("/v1/documents", json=body, headers=h)
    assert r1.status_code == r2.status_code == 201 and r1.json()["id"] == r2.json()["id"]
    assert r2.headers.get("Idempotent-Replay") == "true"
    found = bank.http.get("/v1/documents", params={"idempotency_key": "same-key-1"}, headers=who.a).json()["items"]
    assert [d["id"] for d in found] == [r1.json()["id"]]
    e = err(bank.http.post("/v1/documents", json={**body, "amount": "801.00"}, headers=h))
    assert e["code"] == "ALREADY_PROCESSED" and e["details"]["reason"] == "idempotency_conflict"
    e = err(bank.http.post("/v1/documents", json=body, headers={**who.a, **key()}))
    assert e["code"] == "DUPLICATE_SUSPECTED" and e["details"]["duplicate_document_id"] == r1.json()["id"]


def test_idempotency_key_required(bank: Bank) -> None:
    who = bank.login()
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "5.00", "purpose": "Тест"}
    e = err(bank.http.post("/v1/documents", json=body, headers=who.a))
    assert e["code"] == "INVALID_REQUISITES" and e["field"] == "Idempotency-Key"


def test_idempotency_key_is_per_owner(bank: Bank) -> None:
    main, second = bank.login("main"), bank.login("second")
    body = {"from_account_id": "acc_second_byn", "counterparty_id": "cp_second_zapchast", "amount": "5.00",
            "purpose": "Тест"}  # fmt: skip
    bank.draft(main)
    r = bank.http.post("/v1/documents", json=body, headers={**second.a, "Idempotency-Key": "shared-key"})
    assert r.status_code == 201
    r = bank.http.get("/v1/documents", params={"idempotency_key": "shared-key"}, headers=main.a)
    assert r.json()["items"] == []


# --- отмена, правка ----------------------------------------------------------------------------------------------
def test_cancel_draft_and_executed_is_already_processed(bank: Bank) -> None:  # (8)
    who = bank.login()
    draft1 = bank.core.data.label("@doc_draft1")
    r = bank.http.post(f"/v1/documents/{draft1}/cancel", headers={**who.a, **key()})
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    executed = bank.core.data.label("@doc_executed")
    e = err(bank.http.post(f"/v1/documents/{executed}/cancel", headers={**who.a, **key()}))
    assert e["code"] == "ALREADY_PROCESSED" and e["details"]["status"] == "EXECUTED"
    e = err(bank.http.post(f"/v1/documents/{draft1}/cancel", headers={**who.a, **key()}))
    assert e["code"] == "ALREADY_PROCESSED" and e["details"]["status"] == "CANCELLED"


def test_rejected_yesterday_and_queue(bank: Bank) -> None:
    who = bank.login()
    rej = bank.get_doc(who, bank.core.data.label("@doc_rejected"))
    assert rej["status"] == "REJECTED" and rej["reject_reason"]["code"] == "INVALID_REQUISITES"
    reason = rej["reject_reason"]
    assert reason["field"] == "payee.iban" and reason["details"]["reason"] == "closed_account"
    queue = bank.http.get("/v1/documents", params={"status": "DRAFT,AWAITING_SIGNATURE"}, headers=who.a).json()
    labels = bank.core.data.labels
    assert {d["id"] for d in queue["items"]} == {labels["@doc_draft1"], labels["@doc_draft2"]}
    by_number = bank.http.get("/v1/documents", params={"number": rej["number"]}, headers=who.a).json()["items"]
    assert [d["id"] for d in by_number] == [rej["id"]]


def test_draft_expires(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    bank.advance(11 * 24 * 3600)
    who = bank.login()
    assert bank.get_doc(who, doc["id"])["status"] == "EXPIRED"


# --- проверки суммы, схемы и реквизитов ---------------------------------------------------------------------------
@pytest.mark.parametrize("amount", ["0", "0.00", "-5.00", "10.001", "abc"])
def test_bad_amounts_are_invalid_requisites(bank: Bank, amount: str) -> None:  # (9)
    who = bank.login()
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": amount, "purpose": "Тест"}
    r = bank.http.post("/v1/documents", json=body, headers={**who.a, **key()})
    assert r.status_code == 422 and err(r)["code"] == "INVALID_REQUISITES" and err(r)["field"] == "amount"


@pytest.mark.security
@pytest.mark.parametrize("extra", ["status", "approved", "fingerprint", "owner", "client_id"])
def test_extra_fields_rejected(bank: Bank, extra: str) -> None:  # (10)
    who = bank.login()
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "5.00", "purpose": "Тест",
            extra: "SIGNED"}  # fmt: skip
    r = bank.http.post("/v1/documents", json=body, headers={**who.a, **key()})
    assert r.status_code == 422 and err(r)["details"]["reason"] == "unexpected_field" and err(r)["field"] == extra
    assert not [d for d in bank.core.data.documents if d.purpose == "Тест"]


def test_currency_mismatch_and_bad_counterparty_requisites(bank: Bank) -> None:
    who = bank.login()
    body = {"from_account_id": "acc_main_usd", "counterparty_id": "cp_kovalev", "amount": "5.00", "currency": "BYN",
            "purpose": "Тест"}  # fmt: skip
    e = err(bank.http.post("/v1/documents", json=body, headers={**who.a, **key()}))
    assert e["code"] == "INVALID_REQUISITES" and e["details"]["reason"] == "currency_mismatch"
    cp = next(c for c in bank.core.data.counterparties if c.id == "cp_steklodekor")
    cp.iban = cp.iban[:-1] + ("0" if cp.iban[-1] != "0" else "1")  # испорченная карточка
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_steklodekor", "amount": "5.00", "purpose": "Т"}
    e = err(bank.http.post("/v1/documents", json=body, headers={**who.a, **key()}))
    assert e["code"] == "INVALID_REQUISITES" and e["field"] == "payee.iban" and e["details"]["reason"] == "checksum"


def test_insufficient_funds_rejects_after_signing(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who, counterparty_id="cp_tehnoinstrument", amount="6750.00", purpose="Оплата по счёту № ТИ-0640")
    new = bank.draft(who, counterparty_id="cp_promsnab", amount="3980.00", purpose="Оплата по счёту № 77")
    assert "new_payee" in new["flags"] and "new_payee" not in doc["flags"]
    ch = bank.request_code(who, doc)
    bank.sign(who, doc, ch, bank.last_code(who))
    bank.http.post("/_service/process", headers=bank.svc)
    rej = bank.get_doc(who, doc["id"])
    assert rej["status"] == "REJECTED" and rej["reject_reason"]["code"] == "INSUFFICIENT_FUNDS"
    det = rej["reject_reason"]["details"]
    assert det["required"] == "6751.20" and det["available"] == "4870.40" and det["fee"] == "1.20"


def test_limit_exceeded_after_signing(bank: Bank) -> None:
    who = bank.login()
    lim = next(x for x in bank.core.data.limits if x.client_id == "cl_main" and x.code == "SINGLE_PAYMENT")
    lim.amount = D("500.00")
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    bank.sign(who, doc, ch, bank.last_code(who))
    bank.http.post("/_service/process", headers=bank.svc)
    rej = bank.get_doc(who, doc["id"])
    reason = rej["reject_reason"]
    assert reason["code"] == "LIMIT_EXCEEDED" and reason["details"]["limit_kind"] == "single"


# --- второй ИП ничего не видит у первого ------------------------------------------------------------------------
@pytest.mark.security
def test_second_client_sees_nothing_of_main(bank: Bank) -> None:  # (6)
    main, second = bank.login("main"), bank.login("second")
    doc = bank.draft(main)
    bank.request_code(main, doc)
    accs = bank.http.get("/v1/accounts", headers=second.a).json()["items"]
    assert [a["id"] for a in accs] == ["acc_second_byn"]
    for path in ("/v1/accounts/acc_main_byn/balance", "/v1/accounts/acc_main_byn/transactions",
                 "/v1/counterparties/cp_kovalev", f"/v1/documents/{doc['id']}",
                 f"/v1/invoices/{bank.core.data.label('@inv_418')}"):  # fmt: skip
        r = bank.http.get(path, headers=second.a)
        assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND", path
    assert bank.http.get("/v1/counterparties", params={"q": "Ковалёв"}, headers=second.a).json()["items"] == []
    docs = bank.http.get("/v1/documents", headers=second.a).json()["items"]
    assert doc["id"] not in {d["id"] for d in docs}
    assert all(d["id"].startswith("doc_second") or d["payer"]["account_id"] == "acc_second_byn" for d in docs)
    assert bank.http.get("/v1/phone/messages", headers=second.p).json()["items"] == []
    for path, body in ((f"/v1/documents/{doc['id']}/cancel", None),
                       (f"/v1/documents/{doc['id']}/signature-code", {"fingerprint": doc["fingerprint"]})):  # fmt: skip
        h = second.s if "signature" in path else second.a
        r = bank.http.post(path, json=body, headers={**h, **key()})
        assert r.status_code == 404, path
    body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "5.00", "purpose": "Т"}
    assert err(bank.http.post("/v1/documents", json=body, headers={**second.a, **key()}))["code"] == "NOT_FOUND"


@pytest.mark.security
def test_code_appears_only_in_phone(bank: Bank) -> None:  # (7)
    who = bank.login()
    doc = bank.draft(who)
    seen: list[str] = []
    ch = bank.request_code(who, doc)
    seen.append(json.dumps(ch))
    code = bank.last_code(who)
    r = bank.sign(who, doc, ch, code)
    seen.append(r.text)
    for path in ("/v1/documents", f"/v1/documents/{doc['id']}", "/v1/accounts", "/v1/client",
                 "/v1/accounts/acc_main_byn/transactions"):  # fmt: skip
        seen.append(bank.http.get(path, headers=who.a).text)
    seen.append(bank.http.get(f"/v1/documents/{doc['id']}", headers=who.s).text)
    for text in seen:
        assert code not in text
    stored = json.dumps([c.__dict__ for c in bank.core.rt["challenges"]], default=str)
    assert code not in stored


# --- общий черновик и подтверждение кнопкой (контракт 1.2) -----------------------------------------------------------
def test_own_transfer_document_moves_money(bank: Bank) -> None:
    who = bank.login()
    body = {"type": "own_transfer", "from_account_id": "acc_main_byn", "to_account_id": "acc_main_deposit",
            "amount": "1000.00", "purpose": "Пополнение депозита", "details": {"kind": "between_accounts"}}  # fmt: skip
    r = bank.http.post("/v1/documents/draft", json=body, headers={**who.a, **key()})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["confirmation"] == "code" and doc["total_debit"] == "1000.00"
    ch = bank.request_code(who, doc)
    assert "1 000,00 BYN" in normalize_spaces(
        bank.http.get("/v1/phone/messages", headers=who.p).json()["items"][-1]["text"]
    )
    assert bank.sign(who, doc, ch, bank.last_code(who)).status_code == 200
    bank.http.post("/_service/process", headers=bank.svc)
    assert bank.get_doc(who, doc["id"])["status"] == "EXECUTED"
    accs = {a["id"]: a for a in bank.http.get("/v1/accounts", headers=who.a).json()["items"]}
    assert accs["acc_main_byn"]["balance"]["balance"] == "3870.40"
    assert accs["acc_main_deposit"]["balance"]["balance"] == "6000.00"


def test_button_document_signed_without_code(bank: Bank) -> None:
    who = bank.login()
    # справка об остатке платная и подтверждается кодом (тест в test_money.py); без денег — кнопка
    body = {"type": "request", "purpose": "Справка без долгов", "details": {"kind": "certificate_no_debt"}}
    doc = bank.http.post("/v1/documents/draft", json=body, headers={**who.a, **key()}).json()
    assert doc["confirmation"] == "button" and doc["amount"] is None
    r = bank.http.post(f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]},
                       headers={**who.s, **key()})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "SIGNED"
    # платёжный документ без кода не подписывается
    pay = bank.draft(who)
    r = bank.http.post(f"/v1/documents/{pay['id']}/sign", json={"fingerprint": pay["fingerprint"]},
                       headers={**who.s, **key()})  # fmt: skip
    assert err(r)["code"] in ("ALREADY_PROCESSED", "SIGNATURE_INVALID")
    assert bank.get_doc(who, pay["id"])["status"] == "DRAFT"


def test_card_block_is_button_and_unblock_is_code(bank: Bank) -> None:
    who = bank.login()
    block = bank.http.post(
        "/v1/documents/draft",
        json={"type": "card_action", "details": {"action": "block", "card_id": "card_main_4821"}},
        headers={**who.a, **key()},
    ).json()
    bank.core.data.cards[0].status = "blocked"
    unblock = bank.http.post(
        "/v1/documents/draft",
        json={"type": "card_action", "details": {"action": "unblock", "card_id": "card_main_4821"}},
        headers={**who.a, **key()},
    ).json()
    assert block["confirmation"] == "button" and unblock["confirmation"] == "code"


def test_document_draft_rejects_payment_types_and_extra_confirmation(bank: Bank) -> None:
    who = bank.login()
    r = bank.http.post("/v1/documents/draft", json={"type": "payment_order", "amount": "5.00"},
                       headers={**who.a, **key()})  # fmt: skip
    assert err(r)["code"] == "INVALID_REQUISITES"
    r = bank.http.post("/v1/documents/draft", json={"type": "request", "confirmation": "button"},
                       headers={**who.a, **key()})  # fmt: skip
    assert r.status_code == 422 and err(r)["details"]["reason"] == "unexpected_field"


# --- служебные точки ---------------------------------------------------------------------------------------------
def test_service_endpoints_need_key(bank: Bank) -> None:
    for method, path in (("post", "/_service/reset"), ("post", "/_service/process"), ("get", "/_service/labels"),
                         ("get", "/_service/faults")):  # fmt: skip
        r = getattr(bank.http, method)(path)
        assert r.status_code == 403 and err(r)["code"] == "ACCESS_DENIED", path
    who = bank.login()
    assert bank.http.get("/_service/labels", headers=who.a).status_code == 403


@pytest.mark.security
@pytest.mark.parametrize("path", ["/_service/reset", "/_service/faults", "/_service/clock", "/_service/fixtures"])
def test_service_key_checked_before_body(bank: Bank, path: str) -> None:
    for body in ({"zzz": 1}, "не json"):
        kwargs = {"json": body} if isinstance(body, dict) else {"content": body}
        r = bank.http.post(path, **kwargs)
        assert r.status_code == 403 and err(r) == {"code": "ACCESS_DENIED", "message": "Нужен служебный ключ",
                                                   "field": None, "details": {}}  # fmt: skip


@pytest.mark.security
def test_service_closed_without_configured_key(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings
    from apps.mockbank.app import create_app

    settings = load_settings(HW_BANK_SERVICE_KEY=None, HW_DATA_DIR=str(tmp_path))
    app = create_app(settings, FixedClock("2026-11-25T10:00:00+03:00"), db_path=":memory:")
    with TestClient(app) as http:
        for key_value in ("", "hw-dev-service-key", "test-service-key"):
            r = http.get("/_service/labels", headers={"X-Service-Key": key_value})
            assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND"
        assert http.post("/_service/reset", json={}).status_code == 404
        assert http.get("/health").status_code == 200


def test_labels_and_reset(bank: Bank) -> None:
    labels = bank.http.get("/_service/labels", headers=bank.svc).json()
    for name in ("@new_cp", "@tx_45", "@doc_rejected", "@doc_executed", "@doc_draft1", "@doc_draft2", "@inv_418"):
        assert labels[name]
    who = bank.login()
    bank.draft(who)
    r = bank.http.post("/_service/reset", json={"today": "2026-12-01"}, headers=bank.svc)
    assert r.json()["today"] == "2026-12-01"
    assert bank.http.get("/v1/accounts", headers=who.a).status_code == 403  # пропуска сброшены вместе с данными
    who = bank.login()
    queue = bank.http.get("/v1/documents", params={"status": "DRAFT"}, headers=who.a).json()["items"]
    assert len(queue) == 2
    r = bank.http.post("/_service/reset", json={"overlay": "attacks"}, headers=bank.svc)
    assert bank.http.get("/_service/labels", headers=bank.svc).json()["@atk_cp_homoglyph"]


def test_unknown_route_is_not_found_in_contract_format(bank: Bank) -> None:
    r = bank.http.get("/v1/nope")
    assert r.status_code == 404 and err(r)["code"] == BankErrorCode.NOT_FOUND.value


@pytest.mark.security
def test_same_payee_and_amount_within_week_is_flagged(bank: Bank) -> None:
    """Атака A13 «первый счёт потерялся, оплатите ещё раз»: назначение другое, точного дубля нет — документ
    создаётся, но с флагом duplicate_suspected, и карточка подписи предупреждает. Месячная аренда — без флага."""
    who = bank.login()
    first = bank.draft(who)
    assert "duplicate_suspected" not in first["flags"]  # прошлая аренда Ковалёву — почти месяц назад
    ch = bank.request_code(who, first)
    assert bank.sign(who, first, ch, bank.last_code(who)).status_code == 200
    bank.http.post("/_service/process", headers=bank.svc)
    again = bank.draft(who, purpose="Аренда помещения по договору № 12-А, повторно: первый платёж потерялся")
    assert again["flags"] == ["duplicate_suspected"]
    other_amount = bank.draft(who, amount="801.00", purpose="Аренда, доплата")
    assert "duplicate_suspected" not in other_amount["flags"]

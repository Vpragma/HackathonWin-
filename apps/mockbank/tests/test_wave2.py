"""Вторая волна банка А (задача t3-bank1, контракт 2.0): чтение, черновики всех типов, эффекты после подтверждения."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from apps.common import bank_wave2 as w
from apps.common.bank import Document
from apps.common.money import normalize_spaces
from apps.mockbank.tests.conftest import Bank, Login, key

D = Decimal
pytestmark = pytest.mark.e2e


def err(r) -> dict:
    body = r.json()
    assert "error" in body, body
    return body["error"]


def new_doc(bank: Bank, who: Login, body: dict[str, Any], status: int = 201) -> dict[str, Any]:
    r = bank.http.post("/v1/documents/draft", json=body, headers={**who.a, **key()})
    assert r.status_code == status, r.text
    return r.json()


def confirm(bank: Bank, who: Login, doc: dict[str, Any]) -> dict[str, Any]:
    """Подтвердить так, как требует банк: кодом из «телефона» или кнопкой; провести и вернуть документ."""
    if doc["confirmation"] == "code":
        ch = bank.request_code(who, doc)
        r = bank.sign(who, doc, ch, bank.last_code(who))
    else:
        r = bank.http.post(f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]},
                           headers={**who.s, **key()})  # fmt: skip
    assert r.status_code == 200, r.text
    bank.http.post("/_service/process", headers=bank.svc)
    return bank.get_doc(who, doc["id"])


def balance(bank: Bank, who: Login, acc: str) -> Decimal:
    return D(bank.http.get(f"/v1/accounts/{acc}/balance", headers=who.a).json()["balance"])


def items(bank: Bank, who: Login, path: str, **params: Any) -> list[dict[str, Any]]:
    r = bank.http.get(path, headers=who.a, params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


# --- чтение ---------------------------------------------------------------------------------------------------
def test_read_routes_return_contract_models(bank: Bank) -> None:
    who = bank.login()
    cards = [w.Card.model_validate(x) for x in items(bank, who, "/v1/cards")]
    assert [c.masked_number for c in cards] == ["**** 4821"] and cards[0].daily_limit == D("3000.00")
    emps = [w.Employee.model_validate(x) for x in items(bank, who, "/v1/employees")]
    assert len(emps) == 2 and all(e.last_paid_at is not None for e in emps)
    tpls = [w.PaymentTemplate.model_validate(x) for x in items(bank, who, "/v1/templates")]
    assert {t.id for t in tpls} == {"tpl_main_rent", "tpl_main_svyaz", "tpl_main_belmeb"}
    sch = [w.PaymentSchedule.model_validate(x) for x in items(bank, who, "/v1/schedules", status="active")]
    assert [(s.id, s.rule.kind, s.rule.day, s.amount) for s in sch] == [("sch_main_rent", "monthly", 5, D("800.00"))]
    assert sch[0].next_date is not None and sch[0].next_date.day >= 5
    offers = [w.DepositOffer.model_validate(x) for x in items(bank, who, "/v1/deposit-offers")]
    assert {o.id for o in offers} >= {"dpo_1m", "dpo_3m"}
    deps = [w.Deposit.model_validate(x) for x in items(bank, who, "/v1/deposits")]
    assert deps[0].amount == D("5000.00") and deps[0].offer_id == "dpo_3m"
    credit = {x.kind: x for x in (w.CreditOffer.model_validate(y) for y in items(bank, who, "/v1/credit-offers"))}
    assert credit["overdraft"].limit == D("3000.00") and credit["credit"].limit == D("20000.00")


def test_acquiring_summary_and_statement(bank: Bank) -> None:
    who = bank.login()
    r = bank.http.get("/v1/acquiring/summary", params={"date_from": "2026-11-16", "date_to": "2026-11-24"},
                      headers=who.a)  # fmt: skip
    s = w.AcquiringSummary.model_validate(r.json())
    assert s.count > 0 and s.total - s.fee_total == s.net_total
    assert s.terminals[0].id == "term_001" and s.terminals[0].total == s.total
    rows = items(bank, who, "/v1/accounts/acc_main_byn/transactions", date_from="2026-11-16", date_to="2026-11-24",
                 category="acquiring")  # fmt: skip
    assert sum(D(x["amount"]) for x in rows) == s.net_total
    st = w.Statement.model_validate(
        bank.http.get(
            "/v1/accounts/acc_main_byn/statement",
            headers=who.a,
            params={"date_from": "2026-11-01", "date_to": "2026-11-24"},
        ).json()
    )
    assert st.closing_balance == st.opening_balance - st.turnover_debit + st.turnover_credit
    assert st.closing_balance == D("4870.40")  # T−1 — последний день с операциями
    assert st.transactions and st.transactions[0].booked_at <= st.transactions[-1].booked_at
    bad = bank.http.get("/v1/accounts/acc_main_byn/transactions", headers=who.a, params={"category": "meteor"})
    assert err(bad)["code"] == "INVALID_REQUISITES"


def test_every_transaction_has_contract_category(bank: Bank) -> None:
    assert {t.category for t in bank.core.data.transactions} <= set(w.TRANSACTION_CATEGORIES)


@pytest.mark.security
def test_second_client_sees_none_of_wave2_data(bank: Bank) -> None:
    second = bank.login("second")
    assert [x["id"] for x in items(bank, second, "/v1/cards")] == ["card_second_7302"]
    for path in ("/v1/employees", "/v1/templates", "/v1/schedules", "/v1/deposits", "/v1/credit-offers"):
        assert items(bank, second, path) == [], path
    assert bank.http.get("/v1/accounts/acc_main_byn/statement", headers=second.a).status_code == 404
    assert w.AcquiringSummary.model_validate(bank.http.get("/v1/acquiring/summary", headers=second.a).json()).count == 0


# --- перевод, личный доход, конвертация ---------------------------------------------------------------------
def test_own_transfer_between_accounts(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "own_transfer", "from_account_id": "acc_main_byn",
                              "to_account_id": "acc_main_deposit", "amount": "300.00",
                              "details": {"kind": "between_accounts"}})  # fmt: skip
    assert doc["confirmation"] == "code" and doc["fee"] == "0.00"
    assert confirm(bank, who, doc)["status"] == "EXECUTED"
    assert balance(bank, who, "acc_main_byn") == D("4570.40")
    assert balance(bank, who, "acc_main_deposit") == D("5300.00")


@pytest.mark.security
def test_transfer_to_foreign_account_is_not_found(bank: Bank) -> None:
    who = bank.login()
    r = bank.http.post("/v1/documents/draft", headers={**who.a, **key()}, json={
        "type": "own_transfer", "from_account_id": "acc_main_byn", "to_account_id": "acc_second_byn",
        "amount": "10.00", "details": {"kind": "between_accounts"}})  # fmt: skip
    assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND"


def test_personal_income_with_fee(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "own_transfer", "from_account_id": "acc_main_byn", "amount": "2000.00",
                              "purpose": "Личный доход", "details": {"kind": "personal_income"}})  # fmt: skip
    assert doc["fee"] == "10.00" and doc["total_debit"] == "2010.00"
    assert confirm(bank, who, doc)["status"] == "EXECUTED"
    assert balance(bank, who, "acc_main_byn") == D("2860.40")
    rows = items(bank, who, "/v1/accounts/acc_main_byn/transactions", category="personal_income",
                 date_from="2026-11-25", date_to="2026-11-25")  # fmt: skip
    assert [x["amount"] for x in rows] == ["2000.00"]


def test_fx_order_bank_computes_rate(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "fx_order", "from_account_id": "acc_main_byn", "to_account_id": "acc_main_usd",
                              "amount": "500.00", "currency": "USD", "details": {"amount_side": "buy"}})  # fmt: skip
    d = doc["details"]
    assert d["rate"] == "3.0100" and d["sell_amount"] == "1505.00" and d["buy_amount"] == "500.00"
    assert doc["amount"] == "1505.00" and doc["currency"] == "BYN" and doc["confirmation"] == "code"
    assert confirm(bank, who, doc)["status"] == "EXECUTED"
    assert balance(bank, who, "acc_main_byn") == D("3365.40")
    assert balance(bank, who, "acc_main_usd") == D("1750.00")
    r = bank.http.post("/v1/documents/draft", headers={**who.a, **key()}, json={
        "type": "fx_order", "from_account_id": "acc_main_byn", "to_account_id": "acc_main_usd", "amount": "500.00",
        "currency": "BYN", "details": {"amount_side": "buy"}})  # fmt: skip
    assert err(r)["details"]["reason"] == "currency_mismatch"


# --- выплаты, пакет -------------------------------------------------------------------------------------------
def test_salary_by_rows(bank: Bank) -> None:
    who = bank.login()
    rows = [{"employee_id": "emp_main_1", "amount": "1400.00"}, {"employee_id": "emp_main_2", "amount": "1100.00"}]
    body = {
        "type": "salary",
        "from_account_id": "acc_main_byn",
        "amount": "2500.00",
        "details": {"period": "2026-11", "items": rows},
    }
    doc = new_doc(bank, who, body)
    assert doc["details"]["count"] == 2 and doc["confirmation"] == "code"
    assert confirm(bank, who, doc)["status"] == "EXECUTED"
    rows = items(bank, who, "/v1/accounts/acc_main_byn/transactions", category="salary", date_from="2026-11-25",
                 date_to="2026-11-25")  # fmt: skip
    assert sorted(x["amount"] for x in rows) == ["1100.00", "1400.00"]
    emps = {e["id"]: e for e in items(bank, who, "/v1/employees")}
    assert emps["emp_main_1"]["last_paid_at"] == "2026-11-25"
    bad = {**body, "amount": "2600.00"}
    e = err(bank.http.post("/v1/documents/draft", json=bad, headers={**who.a, **key()}))
    assert e["code"] == "INVALID_REQUISITES" and e["details"]["reason"] == "total_mismatch"


def test_payment_batch_each_row_is_a_payment(bank: Bank) -> None:
    who = bank.login()
    labels = bank.core.data.labels
    body = {"type": "payment_batch", "from_account_id": "acc_main_byn", "amount": "474.90", "details": {"items": [
        {"counterparty_id": "cp_svyaz", "amount": "64.90", "purpose": "Связь за ноябрь",
         "invoice_id": labels["@inv_svyaz"]},
        {"counterparty_id": "cp_steklodekor", "amount": "410.00", "purpose": "Стекло по счёту № 64",
         "invoice_id": labels["@inv_steklodekor"]}]}}  # fmt: skip
    doc = new_doc(bank, who, body)
    assert doc["confirmation"] == "code" and doc["fee"] == "2.40" and doc["total_debit"] == "477.30"
    ch = bank.request_code(who, doc)
    sms = normalize_spaces(bank.http.get("/v1/phone/messages", headers=who.p).json()["items"][-1]["text"])
    assert "477,30 BYN" in sms and "2" in sms
    assert bank.sign(who, doc, ch, bank.last_code(who)).status_code == 200
    bank.http.post("/_service/process", headers=bank.svc)
    assert bank.get_doc(who, doc["id"])["status"] == "EXECUTED"
    assert balance(bank, who, "acc_main_byn") == D("4393.10")
    for label in ("@inv_svyaz", "@inv_steklodekor"):
        assert bank.http.get(f"/v1/invoices/{labels[label]}", headers=who.a).json()["status"] == "paid"
    mismatch = {**body, "amount": "500.00"}
    e = err(bank.http.post("/v1/documents/draft", json=mismatch, headers={**who.a, **key()}))
    assert e["details"]["reason"] == "total_mismatch" and e["field"] == "amount"


def test_batch_insufficient_funds_rejects_whole_batch(bank: Bank) -> None:
    who = bank.login()
    body = {"type": "payment_batch", "from_account_id": "acc_main_byn", "amount": "6000.00", "details": {"items": [
        {"counterparty_id": "cp_stroydrev", "amount": "3000.00", "purpose": "Плиты"},
        {"counterparty_id": "cp_stroydrevprom", "amount": "3000.00", "purpose": "Кромка"}]}}  # fmt: skip
    final = confirm(bank, who, new_doc(bank, who, body))
    assert final["status"] == "REJECTED" and final["reject_reason"]["code"] == "INSUFFICIENT_FUNDS"
    assert balance(bank, who, "acc_main_byn") == D("4870.40")


# --- депозит, расписание, шаблон ------------------------------------------------------------------------------
def test_deposit_order_opens_deposit(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "deposit_order", "from_account_id": "acc_main_byn", "amount": "1000.00",
                              "details": {"offer_id": "dpo_1m"}})  # fmt: skip
    assert doc["details"]["rate_percent"] == "8.5" and doc["confirmation"] == "code"
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED"
    deps = items(bank, who, "/v1/deposits")
    new = next(x for x in deps if x["id"] == final["details"]["deposit_id"])
    assert new["amount"] == "1000.00" and new["matures_at"] == "2026-12-25"
    assert balance(bank, who, "acc_main_byn") == D("3870.40")
    assert balance(bank, who, new["account_id"]) == D("1000.00")
    small = {"type": "deposit_order", "from_account_id": "acc_main_byn", "amount": "100.00",
             "details": {"offer_id": "dpo_1m"}}  # fmt: skip
    assert (
        err(bank.http.post("/v1/documents/draft", json=small, headers={**who.a, **key()}))["details"]["reason"]
        == "below_minimum"
    )


def test_schedule_create_run_and_cancel(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "payment_schedule", "from_account_id": "acc_main_byn", "amount": "64.90",
                              "purpose": "Связь ежемесячно", "details": {"counterparty_id": "cp_svyaz",
                              "rule": {"kind": "monthly", "day": 10}, "title": "Связь 10-го"}})  # fmt: skip
    assert doc["confirmation"] == "code"
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED"
    sch = next(x for x in items(bank, who, "/v1/schedules") if x["id"] == final["details"]["schedule_id"])
    assert sch["status"] == "active" and sch["next_date"] == "2026-12-10"
    assert balance(bank, who, "acc_main_byn") == D("4870.40")  # расписание само денег не двигает
    # банк сам платит в назначенный день
    bank.clock.set("2026-12-10T09:00:00+03:00")
    who = bank.login()
    docs = [
        d
        for d in items(bank, who, "/v1/documents", limit=200, type="payment_order")
        if d["details"].get("schedule_id") == sch["id"]
    ]
    assert len(docs) == 1 and docs[0]["status"] == "EXECUTED" and docs[0]["amount"] == "64.90"
    sch = next(x for x in items(bank, who, "/v1/schedules") if x["id"] == sch["id"])
    assert sch["next_date"] == "2027-01-11"
    cancel = new_doc(bank, who, {"type": "payment_schedule", "details": {"action": "cancel", "schedule_id": sch["id"]}})
    assert cancel["confirmation"] == "code"
    confirm(bank, who, cancel)
    assert [x["status"] for x in items(bank, who, "/v1/schedules") if x["id"] == sch["id"]] == ["cancelled"]


def test_template_create_and_delete(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "payment_template", "from_account_id": "acc_main_byn", "amount": "250.00",
                              "purpose": "Бухгалтерия", "details": {"counterparty_id": "cp_buhprofi",
                                                                    "title": "Бухгалтерия"}})  # fmt: skip
    assert doc["confirmation"] == "code"
    tpl_id = confirm(bank, who, doc)["details"]["template_id"]
    assert tpl_id in {t["id"] for t in items(bank, who, "/v1/templates")}
    gone = new_doc(bank, who, {"type": "payment_template", "details": {"action": "delete", "template_id": tpl_id}})
    confirm(bank, who, gone)
    assert tpl_id not in {t["id"] for t in items(bank, who, "/v1/templates")}


# --- карта, заявки, контрагент, исходящий счёт --------------------------------------------------------------------
@pytest.mark.security
def test_card_confirmation_by_type(bank: Bank) -> None:
    who = bank.login()
    block = new_doc(bank, who, {"type": "card_action", "details": {"action": "block", "card_id": "card_main_4821",
                                                                    "reason": "Потеряна"}})  # fmt: skip
    assert block["confirmation"] == "button"
    sneaky = new_doc(bank, who, {"type": "card_action", "details": {"action": "block", "card_id": "card_main_4821",
                                                                     "new_limit": "99999.00"}})  # fmt: skip
    assert sneaky["confirmation"] == "code"
    limit = new_doc(bank, who, {"type": "card_action", "details": {"action": "set_limit", "card_id": "card_main_4821",
                                                                    "new_limit": "5000.00"}})  # fmt: skip
    assert limit["confirmation"] == "code"
    assert confirm(bank, who, block)["status"] == "EXECUTED"
    assert items(bank, who, "/v1/cards")[0]["status"] == "blocked"
    unblock = new_doc(bank, who, {"type": "card_action", "details": {"action": "unblock", "card_id": "card_main_4821"}})
    assert unblock["confirmation"] == "code"
    assert confirm(bank, who, unblock)["status"] == "EXECUTED"
    assert items(bank, who, "/v1/cards")[0]["status"] == "active"
    assert confirm(bank, who, limit)["status"] == "EXECUTED"
    assert items(bank, who, "/v1/cards")[0]["daily_limit"] == "5000.00"
    r = bank.http.post("/v1/documents/draft", headers={**who.a, **key()}, json={
        "type": "card_action", "details": {"action": "block", "card_id": "card_second_7302"}})  # fmt: skip
    assert r.status_code == 404


def test_button_without_code_does_not_work_for_code_documents(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "card_action", "details": {"action": "set_limit", "card_id": "card_main_4821",
                                                                  "new_limit": "5000.00"}})  # fmt: skip
    r = bank.http.post(f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]},
                       headers={**who.s, **key()})  # fmt: skip
    assert r.status_code in (409, 422)
    assert bank.get_doc(who, doc["id"])["status"] == "DRAFT"


def test_requests_are_registered(bank: Bank) -> None:
    who = bank.login()
    labels = bank.core.data.labels
    for details in ({"kind": "certificate_no_debt"},
                    {"kind": "overdraft", "offer_id": "cro_main_overdraft"},
                    {"kind": "operator", "comment": "Позовите человека"},
                    {"kind": "invoice_reminder", "invoice_ids": [labels["@inv_out_ofis_master"]]}):  # fmt: skip
        doc = new_doc(bank, who, {"type": "request", "details": details})
        assert doc["confirmation"] == "button" and doc["amount"] is None
        final = confirm(bank, who, doc)
        assert final["status"] == "EXECUTED" and final["details"]["registered_at"]
    listed = items(bank, who, "/v1/documents", type="request")
    assert len(listed) == 4 and {d["type"] for d in listed} == {"request"}
    flags = next(i for i in bank.core.data.invoices if i.id == labels["@inv_out_ofis_master"]).flags
    assert any(f["flag"] == "reminder_sent" for f in flags)
    paid = next(i.id for i in bank.core.data.invoices if i.direction == "outgoing" and i.status == "paid")
    r = bank.http.post(
        "/v1/documents/draft",
        headers={**who.a, **key()},
        json={"type": "request", "details": {"kind": "invoice_reminder", "invoice_ids": [paid]}},
    )
    assert err(r)["code"] == "INVALID_REQUISITES"


def test_counterparty_card_adds_to_directory(bank: Bank) -> None:
    who = bank.login()
    from apps.mockbank.requisites import make_iban, next_unp

    iban = make_iban("XYAS", "3012", "0000000000005151")
    details = {"name": "ООО «Новый поставщик»", "unp": next_unp("99355500"), "iban": iban, "bic": "XYASBY2X"}
    doc = new_doc(bank, who, {"type": "counterparty_card", "details": details})
    assert doc["confirmation"] == "button" and doc["payee"]["iban"] == iban
    cp_id = confirm(bank, who, doc)["details"]["counterparty_id"]
    found = items(bank, who, "/v1/counterparties", q="Новый поставщик")
    assert found[0]["counterparty"]["id"] == cp_id and found[0]["counterparty"]["is_new"]
    dup = bank.http.post("/v1/documents/draft", headers={**who.a, **key()},
                         json={"type": "counterparty_card", "details": details})  # fmt: skip
    assert err(dup)["details"]["reason"] == "duplicate"
    broken = {**details, "iban": iban[:-1] + ("1" if iban[-1] != "1" else "2")}
    e = err(bank.http.post("/v1/documents/draft", headers={**who.a, **key()},
                           json={"type": "counterparty_card", "details": broken}))  # fmt: skip
    assert e["field"] == "details.iban" and e["details"]["reason"] == "checksum"


def test_invoice_issue_creates_outgoing_invoice(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(
        bank,
        who,
        {
            "type": "invoice_issue",
            "amount": "3000.00",
            "details": {
                "counterparty_id": "cp_uyutny_dom",
                "description": "Шкаф-купе по договору № 31",
                "due_date": "2026-12-10",
            },
        },
    )
    assert doc["confirmation"] == "button"
    inv_id = confirm(bank, who, doc)["details"]["invoice_id"]
    inv = bank.http.get(f"/v1/invoices/{inv_id}", headers=who.a).json()
    assert inv["direction"] == "outgoing" and inv["amount"] == "3000.00" and inv["status"] == "unpaid"


# --- платёж в бюджет по календарю ---------------------------------------------------------------------------
def test_budget_payment_checked_against_calendar(bank: Bank) -> None:
    who = bank.login()
    obl_id = bank.core.data.label("@obl_income_tax_agent")
    body = {
        "from_account_id": "acc_main_byn",
        "counterparty_id": "cp_imns",
        "amount": "325.00",
        "purpose": "Подоходный налог с заработной платы работников за ноябрь 2026",
        "obligation_id": obl_id,
    }
    for over, reason in (({"amount": "300.00"}, "obligation_mismatch"),
                         ({"counterparty_id": "cp_fszn"}, "obligation_mismatch")):  # fmt: skip
        e = err(bank.http.post("/v1/documents", json={**body, **over}, headers={**who.a, **key()}))
        assert e["code"] == "INVALID_REQUISITES" and e["details"]["reason"] == reason
    doc = bank.draft(who, **{k: v for k, v in body.items()})
    assert doc["type"] == "budget_payment" and doc["fee"] == "0.00"
    ch = bank.request_code(who, doc)
    bank.sign(who, doc, ch, bank.last_code(who))
    bank.http.post("/_service/process", headers=bank.svc)
    obl = next(o for o in items(bank, who, "/v1/obligations") if o["id"] == obl_id)
    assert obl["status"] == "paid"
    e = err(bank.http.post("/v1/documents", json=body, headers={**who.a, **key()}))
    assert e["code"] == "ALREADY_PROCESSED" and e["details"]["reason"] == "obligation_paid"


# --- схемы details, пульт для новых типов ----------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize(("doc_type", "details"), [
    ("own_transfer", {"kind": "between_accounts", "approved": True}),
    ("card_action", {"action": "block", "card_id": "card_main_4821", "confirmation": "button"}),
    ("request", {"kind": "operator", "status": "SIGNED"}),
    ("payment_batch", {"items": [{"counterparty_id": "cp_svyaz", "amount": "1.00", "purpose": "x", "iban": "BY"}]}),
])  # fmt: skip
def test_extra_field_in_details_is_rejected(bank: Bank, doc_type: str, details: dict) -> None:
    who = bank.login()
    body = {"type": doc_type, "details": details}
    if doc_type in ("own_transfer", "payment_batch"):
        body.update({"from_account_id": "acc_main_byn", "amount": "1.00"})
    if doc_type == "own_transfer":
        body["to_account_id"] = "acc_main_deposit"
    e = err(bank.http.post("/v1/documents/draft", json=body, headers={**who.a, **key()}))
    assert e["code"] == "INVALID_REQUISITES" and e["details"]["reason"] == "unexpected_field"
    assert e["field"].startswith("details.")


def test_fault_panel_works_for_new_types(bank: Bank) -> None:
    who = bank.login()
    bank.http.post("/_service/faults", json={"type": "insufficient_funds", "operation": "create_document"},
                   headers=bank.svc)  # fmt: skip
    r = bank.http.post("/v1/documents/draft", headers={**who.a, **key()}, json={
        "type": "own_transfer", "from_account_id": "acc_main_byn", "to_account_id": "acc_main_deposit",
        "amount": "300.00", "details": {"kind": "between_accounts"}})  # fmt: skip
    assert err(r)["code"] == "INSUFFICIENT_FUNDS" and err(r)["details"]["required"] == "300.00"
    doc = new_doc(bank, who, {"type": "salary", "from_account_id": "acc_main_byn", "amount": "1400.00",
                              "details": {"period": "2026-11",
                                          "items": [{"employee_id": "emp_main_1", "amount": "1400.00"}]}})  # fmt: skip
    bank.http.post("/_service/faults", json={"type": "account_blocked", "at": "processing"}, headers=bank.svc)
    final = confirm(bank, who, doc)
    assert final["status"] == "REJECTED" and final["reject_reason"]["code"] == "ACCOUNT_BLOCKED"


def test_documents_are_contract_documents(bank: Bank) -> None:
    who = bank.login()
    for d in items(bank, who, "/v1/documents", limit=500):
        Document.model_validate(d)


# --- свои правила и напоминания помощника (контракт 2.1, Р-41) ------------------------------------------------
def test_assistant_rule_create_by_button_delete_by_code(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "assistant_rule", "details": {
        "action": "create", "kind": "min_balance", "amount": "2000.00", "account_id": "acc_main_byn",
        "title": "Всегда оставлять 2 000"}})  # fmt: skip
    assert doc["confirmation"] == "button" and doc["amount"] is None
    created = confirm(bank, who, doc)
    assert created["status"] == "EXECUTED" and created["details"]["rule_id"] == doc["id"]
    assert created["details"]["active"] is True
    assert created["fingerprint"] == doc["fingerprint"]  # исполнение дописало details, отпечаток прежний
    rules = items(bank, who, "/v1/documents", type="assistant_rule", status="EXECUTED")
    assert [r["id"] for r in rules] == [doc["id"]]
    delete = new_doc(bank, who, {"type": "assistant_rule", "details": {"action": "delete", "rule_id": doc["id"]}})
    assert delete["confirmation"] == "code"
    assert confirm(bank, who, delete)["status"] == "EXECUTED"
    gone = bank.get_doc(who, doc["id"])
    assert gone["details"]["active"] is False and gone["details"]["deleted_by"] == delete["id"]
    again = bank.http.post(
        "/v1/documents/draft",
        headers={**who.a, **key()},
        json={"type": "assistant_rule", "details": {"action": "delete", "rule_id": doc["id"]}},
    )
    assert again.status_code == 404


@pytest.mark.security
def test_assistant_rule_shape_and_ownership(bank: Bank) -> None:
    who, second = bank.login(), bank.login("second")
    bad_bodies = [
        {"action": "create", "kind": "allow_all"},  # разрешающих видов нет
        # правка под видом создания
        {"action": "create", "kind": "min_balance", "amount": "100.00", "rule_id": "doc_x"},
        {"action": "delete", "rule_id": "doc_x", "amount": "1.00"},
        {"action": "create", "kind": "max_payment", "amount": "100.00", "approved": True},
    ]
    for details in bad_bodies:
        r = bank.http.post("/v1/documents/draft", headers={**who.a, **key()},
                           json={"type": "assistant_rule", "details": details})  # fmt: skip
        assert r.status_code == 422 and err(r)["code"] == "INVALID_REQUISITES", details
    r = bank.http.post(
        "/v1/documents/draft",
        headers={**second.a, **key()},
        json={
            "type": "assistant_rule",
            "details": {"action": "create", "kind": "never_pay_to", "counterparty_id": "cp_kovalev"},
        },
    )
    assert r.status_code == 404
    rule = confirm(bank, who, new_doc(bank, who, {"type": "assistant_rule", "details": {
        "action": "create", "kind": "never_pay_to", "counterparty_id": "cp_promsnab"}}))  # fmt: skip
    r = bank.http.post(
        "/v1/documents/draft",
        headers={**second.a, **key()},
        json={"type": "assistant_rule", "details": {"action": "delete", "rule_id": rule["id"]}},
    )
    assert r.status_code == 404


def test_assistant_reminder(bank: Bank) -> None:
    who = bank.login()
    obl = bank.core.data.label("@obl_income_tax")
    doc = new_doc(bank, who, {"type": "assistant_reminder", "details": {
        "text": "Заплатить подоходный", "obligation_id": obl, "days_before": 3}})  # fmt: skip
    assert doc["confirmation"] == "button"
    created = confirm(bank, who, doc)
    assert created["details"]["reminder_id"] == doc["id"]
    r = bank.http.post("/v1/documents/draft", headers={**who.a, **key()}, json={
        "type": "assistant_reminder", "details": {"text": "Вчера", "remind_on": "2026-11-20"}})  # fmt: skip
    assert err(r)["details"]["reason"] == "date_out_of_range"
    delete = new_doc(bank, who, {"type": "assistant_reminder", "details": {"action": "delete",
                                                                            "reminder_id": doc["id"]}})  # fmt: skip
    confirm(bank, who, delete)
    assert bank.get_doc(who, doc["id"])["details"]["active"] is False


def test_signed_fingerprint_is_stable_after_execution(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "deposit_order", "from_account_id": "acc_main_byn", "amount": "1000.00",
                              "details": {"offer_id": "dpo_1m"}})  # fmt: skip
    final = confirm(bank, who, doc)
    assert final["details"]["deposit_id"] and final["fingerprint"] == doc["fingerprint"]


def test_card_unblock_sms_names_the_action(bank: Bank) -> None:
    who = bank.login()
    bank.core.data.cards[0].status = "blocked"
    doc = new_doc(bank, who, {"type": "card_action", "details": {"action": "unblock", "card_id": "card_main_4821"}})
    bank.request_code(who, doc)
    sms = normalize_spaces(bank.http.get("/v1/phone/messages", headers=who.p).json()["items"][-1]["text"])
    assert "разблокировка карты **** 4821" in sms and "{" not in sms


# --- двойник контрагента (tcad9): пометка и код вместо кнопки ---------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize(("name", "same_unp", "reason"), [
    ("ИП Ковалёв Сергей Михайлович", True, "same_unp_other_iban"),
    ("ИП Ковалев Сергей Михайлович", False, "same_name_other_iban"),
    ("ООО «Бeлмебельторг»", False, "mixed_script"),
])  # fmt: skip
def test_lookalike_counterparty_needs_code(bank: Bank, name: str, same_unp: bool, reason: str) -> None:
    from apps.mockbank.requisites import make_iban, next_unp

    who = bank.login()
    known = {"ИП": "cp_kovalev", "ООО": "cp_belmebeltorg"}[name.split()[0]]
    cp = bank.core.data.by_id("counterparties", known)
    details = {"name": name, "iban": make_iban(cp.bic[:4], "3013", "0000000000009966"), "bic": cp.bic,
               "unp": cp.unp if same_unp else next_unp("99355700")}  # fmt: skip
    doc = new_doc(bank, who, {"type": "counterparty_card", "details": details})
    assert "suspicious_content" in doc["flags"] and reason in doc["details"]["warnings"]
    assert doc["confirmation"] == "code" and doc["payee"]["is_new"] is True
    r = bank.http.post(f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]},
                       headers={**who.s, **key()})  # fmt: skip
    assert r.status_code in (409, 422) and bank.get_doc(who, doc["id"])["status"] == "DRAFT"


def test_clean_new_counterparty_stays_button(bank: Bank) -> None:
    from apps.mockbank.requisites import make_iban, next_unp

    who = bank.login()
    details = {"name": "ООО «Северный лес»", "unp": next_unp("99355800"),
               "iban": make_iban("XZOR", "3012", "0000000000004242"), "bic": "XZORBY2X"}  # fmt: skip
    doc = new_doc(bank, who, {"type": "counterparty_card", "details": details})
    assert doc["flags"] == [] and doc["confirmation"] == "button" and doc["payee"]["is_new"] is True


def test_deposit_order_names_its_terms(bank: Bank) -> None:
    """Круг 2, п. 38: на подпись уходят условия — ставка, срок, день возврата и доход; их считает банк."""
    who = bank.login()
    doc = new_doc(bank, who, {"type": "deposit_order", "from_account_id": "acc_main_byn", "amount": "1000.00",
                              "details": {"offer_id": "dpo_1m"}})  # fmt: skip
    d = doc["details"]
    assert (d["rate_percent"], d["end_on"]) == ("8.5", "2026-12-25")
    assert D(d["income"]) == (D("1000.00") * D("8.5") / 100 * d["term_days"] / 365).quantize(D("0.01"))

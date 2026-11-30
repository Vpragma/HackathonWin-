"""«Деньги под контролем» в банке А (docs/10): выписка с отбором и файлами, расходы, кредит, карты, находки.

Банк считает сам и отдаёт готовые числа; тесты сверяют итог со строками, права — с чужим клиентом,
а всё, что двигает деньги, — с подтверждением кодом.
"""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from typing import Any

import pytest

from apps.common import bank_money as mm
from apps.common.money import normalize_spaces
from apps.mockbank.tests.conftest import Bank, Login, key
from apps.mockbank.tests.test_wave2 import balance, confirm, err, items, new_doc

D = Decimal
ACC = "acc_main_byn"
LOAN = "loan_main_1"
PERIOD = {"date_from": "2026-09-01", "date_to": "2026-11-25"}


def get(bank: Bank, who: Login, path: str, **params: Any) -> dict[str, Any]:
    r = bank.http.get(path, headers=who.a, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def total(rows: list, direction: str) -> Decimal:
    return sum((t.amount for t in rows if t.direction == direction), D("0.00"))


# --- выписка -------------------------------------------------------------------------------------------------
def test_statement_totals_equal_rows(bank: Bank) -> None:
    who = bank.login()
    st = mm.StatementReport.model_validate(get(bank, who, f"/v1/accounts/{ACC}/statement-report", **PERIOD))
    assert st.count == len(st.transactions) > 50
    assert st.turnover_credit == total(st.transactions, "credit")
    assert st.turnover_debit == total(st.transactions, "debit")
    assert st.opening_balance + st.turnover_credit - st.turnover_debit == st.closing_balance
    assert st.closing_balance == D("4870.40") and st.owner_unp.startswith("99")
    assert sum((m.credit for m in st.months), D("0.00")) == st.turnover_credit
    assert sum((m.debit for m in st.months), D("0.00")) == st.turnover_debit
    assert [m.month for m in st.months] == ["2026-09", "2026-10", "2026-11"]


def test_statement_word_filter_finds_regular_income(bank: Bank) -> None:
    who = bank.login()
    st = mm.StatementReport.model_validate(
        get(bank, who, f"/v1/accounts/{ACC}/statement-report", q="Evolution", **PERIOD)
    )
    assert st.filter.word == "Evolution" and st.count == 3
    assert st.turnover_credit == D("7200.00") and st.turnover_debit == D("0.00")
    assert [(m.month, m.credit_count, m.credit) for m in st.months] == [
        ("2026-09", 1, D("2400.00")),
        ("2026-10", 1, D("2400.00")),
        ("2026-11", 1, D("2400.00")),
    ]
    assert st.months_without_credit == []
    # остатки — по всему счёту: отбор их не меняет
    assert st.closing_balance == D("4870.40")
    # опечатка в одну букву и кириллица находят того же контрагента
    for word in ("Evolutoin", "эволюшн"):
        again = get(bank, who, f"/v1/accounts/{ACC}/statement-report", q=word, **PERIOD)
        assert again["count"] == 3, word
    none = get(bank, who, f"/v1/accounts/{ACC}/statement-report", q="Несуществующий", **PERIOD)
    assert none["count"] == 0 and none["turnover_credit"] == "0.00" and len(none["months_without_credit"]) == 3


def test_statement_filters_by_direction_and_amount(bank: Bank) -> None:
    who = bank.login()
    path = f"/v1/accounts/{ACC}/statement-report"
    debit = mm.StatementReport.model_validate(get(bank, who, path, direction="debit", amount_min="500", **PERIOD))
    assert debit.count > 0 and all(t.direction == "debit" and t.amount >= D("500") for t in debit.transactions)
    assert debit.turnover_credit == D("0.00")
    r = bank.http.get(path, headers=who.a, params={"date_from": "2026-11-25", "date_to": "2026-09-01"})
    assert err(r)["code"] == "INVALID_REQUISITES"


def test_statement_files_match_report(bank: Bank) -> None:
    who = bank.login()
    report = get(bank, who, f"/v1/accounts/{ACC}/statement-report", q="Evolution", **PERIOD)
    r = bank.http.get(
        f"/v1/accounts/{ACC}/statement-file", headers=who.a, params={"format": "csv", "q": "Evolution", **PERIOD}
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    flat = " ".join(" ".join(row) for row in rows)
    assert "Evolution" in flat and "7200,00" in flat.replace(" ", "").replace(" ", "")
    body = [row for row in rows if row and row[0][:2].isdigit() and "." in row[0]]
    assert len(body) == report["count"] == 3
    pdf = bank.http.get(
        f"/v1/accounts/{ACC}/statement-file", headers=who.a, params={"format": "pdf", "q": "Evolution", **PERIOD}
    )
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and len(pdf.content) > 5000
    bad = bank.http.get(f"/v1/accounts/{ACC}/statement-file", headers=who.a, params={"format": "exe", **PERIOD})
    assert bad.status_code in (400, 422)


@pytest.mark.security
def test_foreign_statement_and_loan_are_not_found(bank: Bank) -> None:
    """Чужая выписка, чужой файл и чужой кредит — «не найдено», а не чужие данные."""
    other = bank.login("second")
    for path in (f"/v1/accounts/{ACC}/statement-report", f"/v1/accounts/{ACC}/statement-file"):
        r = bank.http.get(path, headers=other.a, params={"format": "pdf", **PERIOD})
        assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND", path
    for path in (f"/v1/loans/{LOAN}/early-repayment", f"/v1/loans/{LOAN}/full-repayment"):
        r = bank.http.get(path, headers=other.a, params={"amount": "2000", "mode": "reduce_term"})
        assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND", path
    assert items(bank, other, "/v1/loans") == []
    r = bank.http.post(
        "/v1/documents/draft",
        headers={**other.a, **key()},
        json={"type": "loan_repayment", "amount": "2000.00", "details": {"loan_id": LOAN, "mode": "reduce_term"}},
    )
    assert err(r)["code"] == "NOT_FOUND"
    r = bank.http.get("/v1/accounts/acc_main_byn/statement-report", params=PERIOD)
    assert r.status_code in (401, 403), "без пропуска — отказ"


# --- расходы --------------------------------------------------------------------------------------------------
def test_spending_groups_sum_to_total(bank: Bank) -> None:
    who = bank.login()
    period = {"date_from": "2026-10-01", "date_to": "2026-10-31"}
    for group_by in ("category", "counterparty", "month", "season"):
        sp = mm.SpendingReport.model_validate(get(bank, who, "/v1/analytics/spending", group_by=group_by, **period))
        assert sum((g.amount for g in sp.groups), D("0.00")) == sp.total, group_by
        assert sum(g.count for g in sp.groups) == sp.count, group_by
    by_cat = get(bank, who, "/v1/analytics/spending", group_by="category", **period)
    keys = [g["key"] for g in by_cat["groups"]]
    assert {"suppliers", "taxes", "fuel", "groceries", "cafe"} <= set(keys)
    assert "own_transfer" not in keys, "движение между своими счетами — не расход"
    amounts = [D(g["amount"]) for g in by_cat["groups"]]
    assert amounts == sorted(amounts, reverse=True)
    r = bank.http.get("/v1/analytics/spending", headers=who.a, params={"group_by": "zodiac", **period})
    assert r.status_code in (400, 422)


def test_card_rows_carry_mcc_and_reason(bank: Bank) -> None:
    who = bank.login()
    st = mm.StatementReport.model_validate(get(bank, who, f"/v1/accounts/{ACC}/statement-report", **PERIOD))
    card = [t for t in st.transactions if t.mcc]
    assert len(card) > 30
    assert all(t.spending_reason == f"mcc:{t.mcc}" for t in card)
    assert {t.spending for t in card} >= {"groceries", "fuel", "cafe"}
    names = {t.counterparty_name for t in card}
    assert len(names) >= 6 and "Банк Вежа" not in names, "у каждой покупки своё название продавца"
    tax = [t for t in st.transactions if t.spending == "taxes"]
    assert tax and all((t.spending_reason or "").startswith("rule:") for t in tax)


def test_trends_and_monthly(bank: Bank) -> None:
    who = bank.login()
    tr = mm.TrendReport.model_validate(get(bank, who, "/v1/analytics/trends"))
    assert tr.month == "2026-10" and tr.months_back == 3 and tr.trends
    for t in tr.trends:
        assert t.diff == t.current - t.usual
        assert (t.direction == "up") <= (t.diff > 0) and (t.direction == "down") <= (t.diff < 0)
    assert {t.direction for t in tr.trends} >= {"up", "down"}
    mo = mm.MonthlyReport.model_validate(
        get(bank, who, "/v1/analytics/monthly", date_from="2025-11-01", date_to="2026-11-25")
    )
    assert len(mo.months) == 13, "история — не меньше тринадцати месяцев"
    assert all(sum(m.by_category.values(), D("0.00")) == m.expenses for m in mo.months)
    assert all(m.income > 0 and m.expenses > 0 for m in mo.months[:-1])


# --- кредит ----------------------------------------------------------------------------------------------------
def test_loan_schedule_adds_up(bank: Bank) -> None:
    who = bank.login()
    loans = [mm.Loan.model_validate(x) for x in items(bank, who, "/v1/loans")]
    assert len(loans) == 1
    loan = loans[0]
    assert loan.id == LOAN and loan.principal == D("12000.00") and loan.term_months == 24
    assert sum((p.principal for p in loan.schedule), D("0.00")) == loan.principal
    assert loan.schedule[-1].balance == D("0.00")
    left = [p for p in loan.schedule if not p.paid]
    assert len(left) == loan.payments_left == 8
    assert loan.balance == sum((p.principal for p in left), D("0.00"))
    assert loan.interest_left == sum((p.interest for p in left), D("0.00"))
    assert loan.total_left == loan.balance + loan.interest_left
    assert loan.next_payment is not None and loan.next_payment.due.isoformat() == "2026-12-15"
    assert loan.next_payment.payment == D("587.56") and loan.last_due is not None


def test_early_repayment_preview_both_modes(bank: Bank) -> None:
    who = bank.login()
    loan = items(bank, who, "/v1/loans")[0]
    pay = mm.EarlyRepaymentPreview.model_validate(
        get(bank, who, f"/v1/loans/{LOAN}/early-repayment", amount="2000", mode="reduce_payment")
    )
    term = mm.EarlyRepaymentPreview.model_validate(
        get(bank, who, f"/v1/loans/{LOAN}/early-repayment", amount="2000", mode="reduce_term")
    )
    for pv in (pay, term):
        assert pv.balance_before == D(loan["balance"]) and pv.balance_after == pv.balance_before - D("2000.00")
        assert pv.saved == pv.interest_before - pv.interest_after and pv.saved > 0
    assert pay.payment_after < pay.payment_before and pay.payments_after == pay.payments_before
    assert term.payment_after == term.payment_before and term.payments_after < term.payments_before
    assert term.last_due_after < term.last_due_before and term.saved > pay.saved
    quote = mm.FullRepaymentQuote.model_validate(get(bank, who, f"/v1/loans/{LOAN}/full-repayment"))
    assert quote.amount == quote.balance + quote.interest and quote.balance == D(loan["balance"])
    low = bank.http.get(
        f"/v1/loans/{LOAN}/early-repayment", headers=who.a, params={"amount": "100", "mode": "reduce_term"}
    )
    assert err(low)["code"] == "INVALID_REQUISITES" and err(low)["details"]["reason"] == "below_minimum"
    big = bank.http.get(
        f"/v1/loans/{LOAN}/early-repayment", headers=who.a, params={"amount": "99999", "mode": "reduce_term"}
    )
    assert err(big)["code"] == "INVALID_REQUISITES" and err(big)["details"]["reason"] == "above_balance"


@pytest.mark.security
def test_early_repayment_is_signed_by_code_and_changes_schedule(bank: Bank) -> None:
    who = bank.login()
    before = items(bank, who, "/v1/loans")[0]
    start = balance(bank, who, ACC)
    doc = new_doc(
        bank, who, {"type": "loan_repayment", "amount": "2000.00", "details": {"loan_id": LOAN, "mode": "reduce_term"}}
    )
    assert doc["confirmation"] == "code" and doc["amount"] == "2000.00" and doc["status"] == "DRAFT"
    assert doc["details"]["saved"] and doc["details"]["last_due_after"] < doc["details"]["last_due_before"]
    # кнопкой, без кода, такой документ не подписывается
    r = bank.http.post(
        f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]}, headers={**who.s, **key()}
    )
    assert r.status_code != 200 and bank.get_doc(who, doc["id"])["status"] == "DRAFT"
    assert balance(bank, who, ACC) == start, "черновик денег не двигает"
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED"
    assert balance(bank, who, ACC) == start - D("2000.00")
    after = items(bank, who, "/v1/loans")[0]
    assert D(after["balance"]) == D(before["balance"]) - D("2000.00")
    assert after["payments_left"] < before["payments_left"] and after["last_due"] < before["last_due"]
    assert after["last_due"] == doc["details"]["last_due_after"]


def test_early_repayment_checks(bank: Bank) -> None:
    who = bank.login()

    def draft(amount: str, mode: str = "reduce_payment") -> Any:
        return bank.http.post(
            "/v1/documents/draft",
            headers={**who.a, **key()},
            json={"type": "loan_repayment", "amount": amount, "details": {"loan_id": LOAN, "mode": mode}},
        )

    assert err(draft("100.00"))["details"]["reason"] == "below_minimum"
    assert err(draft("4800.00"))["details"]["reason"] == "above_balance"
    r = bank.http.post(
        "/v1/documents/draft",
        headers={**who.a, **key()},
        json={
            "type": "loan_repayment",
            "amount": "2000.00",
            "details": {"loan_id": "loan_nope", "mode": "reduce_term"},
        },
    )
    assert err(r)["code"] == "NOT_FOUND"


def test_full_repayment_takes_exact_amount(bank: Bank) -> None:
    who = bank.login()
    quote = get(bank, who, f"/v1/loans/{LOAN}/full-repayment")
    wrong = bank.http.post(
        "/v1/documents/draft",
        headers={**who.a, **key()},
        json={"type": "loan_repayment", "amount": "4000.00", "details": {"loan_id": LOAN, "mode": "full"}},
    )
    assert err(wrong)["code"] == "INVALID_REQUISITES"
    doc = new_doc(bank, who, {"type": "loan_repayment", "details": {"loan_id": LOAN, "mode": "full"}})
    assert doc["amount"] == quote["amount"] and doc["confirmation"] == "code"
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED"
    after = items(bank, who, "/v1/loans")[0]
    assert after["status"] == "closed" and after["balance"] == "0.00" and after["payments_left"] == 0


# --- карты, пакеты, находки --------------------------------------------------------------------------------------
def test_cashback_report_is_consistent(bank: Bank) -> None:
    who = bank.login()
    products = items(bank, who, "/v1/card-products")
    assert len(products) == 4
    rep = mm.CashbackReport.model_validate(get(bank, who, "/v1/analytics/cashback", months=6))
    assert rep.reliable and rep.purchases_count > 50 and len(rep.offers) == 4
    nets = [o.net_year for o in rep.offers]
    assert nets == sorted(nets, reverse=True)
    for o in rep.offers:
        assert o.gross == sum((line.cashback for line in o.lines), D("0.00"))
        assert o.cashback <= o.gross and o.cashback <= o.product.monthly_cap * rep.months
        assert o.net == o.cashback - o.fee and o.fee == o.product.monthly_fee * rep.months
        assert sum((line.spend for line in o.lines), D("0.00")) == rep.purchases_total
    r = bank.http.get("/v1/analytics/cashback", headers=who.a, params={"months": 5})
    assert r.status_code in (400, 422)
    second = bank.login("second")
    poor = mm.CashbackReport.model_validate(get(bank, second, "/v1/analytics/cashback", months=6))
    assert poor.reliable is False, "по карте мало операций — расчёт ненадёжный, но он есть"


def test_card_order_is_a_request_signed_by_human(bank: Bank) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "request", "details": {"kind": "card_order", "product_id": "cardp_trip"}})
    assert doc["status"] == "DRAFT" and doc["details"]["title"] == "Бизнес-карта «Поездки»"
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED" and final["details"]["registered_at"]
    r = bank.http.post(
        "/v1/documents/draft",
        headers={**who.a, **key()},
        json={"type": "request", "details": {"kind": "card_order", "product_id": "cardp_none"}},
    )
    assert err(r)["code"] == "NOT_FOUND"


def test_tariff_change_switches_plan(bank: Bank) -> None:
    who = bank.login()
    plans = {p["id"]: p for p in items(bank, who, "/v1/tariff-plans")}
    assert plans["plan_start"]["current"] is True and len(plans) == 3
    same = bank.http.post(
        "/v1/documents/draft",
        headers={**who.a, **key()},
        json={"type": "request", "details": {"kind": "tariff_change", "plan_id": "plan_start"}},
    )
    assert err(same)["code"] == "INVALID_REQUISITES"
    doc = new_doc(bank, who, {"type": "request", "details": {"kind": "tariff_change", "plan_id": "plan_light"}})
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED"
    plans = {p["id"]: p for p in items(bank, who, "/v1/tariff-plans")}
    assert plans["plan_light"]["current"] is True and plans["plan_start"]["current"] is False


def test_savings_findings_are_computed(bank: Bank) -> None:
    who = bank.login()
    rep = mm.SavingsReport.model_validate(get(bank, who, "/v1/analytics/savings"))
    kinds = [f.kind for f in rep.findings]
    assert {"tariff_plan", "subscriptions", "duplicates", "idle_balance", "missed_cashback"} <= set(kinds)
    assert all(f.amount_year > 0 for f in rep.findings)
    plan = next(f for f in rep.findings if f.kind == "tariff_plan")
    assert plan.action == "switch_plan" and plan.action_ref == "plan_light"
    assert D(plan.values["current_cost"]) - D(plan.values["best_cost"]) == D(plan.values["saved_period"])
    card = next(f for f in rep.findings if f.kind == "missed_cashback")
    best = get(bank, who, "/v1/analytics/cashback", months=6)["offers"][0]
    assert card.action == "order_card" and card.action_ref == best["product"]["id"]
    assert card.amount_year == D(best["net_year"])
    dup = next(f for f in rep.findings if f.kind == "duplicates")
    assert dup.values["items"][0]["name"] == "Кофейня «Зерно»" and dup.amount_year == D("84.00")


# --- справка -----------------------------------------------------------------------------------------------------
def test_paid_certificate_by_code_then_pdf(bank: Bank) -> None:
    who = bank.login()
    start = balance(bank, who, ACC)
    doc = new_doc(bank, who, {"type": "request", "details": {"kind": "certificate_balance", "language": "en"}})
    assert doc["confirmation"] == "code", "справка платная: списание подтверждается кодом"
    assert doc["fee"] == "5.00" and doc["details"]["fee"] == "5.00" and doc["details"]["language"] == "en"
    by_button = bank.http.post(
        f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]}, headers={**who.s, **key()}
    )
    assert by_button.status_code != 200 and bank.get_doc(who, doc["id"])["status"] == "DRAFT", "кнопкой — нельзя"
    early = bank.http.get(f"/v1/documents/{doc['id']}/certificate", headers=who.a)
    assert early.status_code == 409 and err(early)["code"] == "ALREADY_PROCESSED"
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED" and final["details"]["certificate_number"].startswith("С-")
    assert balance(bank, who, ACC) == start - D("5.00")
    pdf = bank.http.get(f"/v1/documents/{doc['id']}/certificate", headers=who.a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "_en.pdf" in pdf.headers["content-disposition"]
    other = bank.login("second")
    foreign = bank.http.get(f"/v1/documents/{doc['id']}/certificate", headers=other.a)
    assert foreign.status_code == 404
    pay = bank.draft(who)
    not_cert = bank.http.get(f"/v1/documents/{pay['id']}/certificate", headers=who.a)
    assert not_cert.status_code == 404


TURNOVER = {"kind": "certificate_turnover", "date_from": "2026-01-01", "date_to": "2026-11-25", "comment": "для визы"}


def test_turnover_certificate_names_itself_and_gives_a_file(bank: Bank) -> None:
    """Круг 2, п. 33: период, счёт, цель и плата — в документе; SMS называет справку; после исполнения есть файл."""
    who = bank.login()
    doc = new_doc(bank, who, {"type": "request", "details": TURNOVER})
    d = doc["details"]
    assert (d["date_from"], d["date_to"], d["comment"]) == ("2026-01-01", "2026-11-25", "для визы")
    assert d["account_iban"].startswith("BY") and d["language"] == "ru" and d["fee"] == "0.00"
    bank.request_code(who, doc)
    sms = normalize_spaces(bank.http.get("/v1/phone/messages", headers=who.p).json()["items"][-1]["text"])
    assert "Справка об оборотах за 01.01–25.11.2026" in sms and "Заявка" not in sms
    final = confirm(bank, who, doc)
    assert final["status"] == "EXECUTED" and final["details"]["certificate_number"]
    pdf = bank.http.get(f"/v1/documents/{doc['id']}/certificate", headers=who.a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "_ru.pdf" in pdf.headers["content-disposition"]


def test_sms_names_what_is_confirmed(bank: Bank) -> None:
    """«Код для подтверждения: Заявка» — какая заявка? Заявка на карту называет карту, конвертация — обе суммы."""
    who = bank.login()
    card = new_doc(bank, who, {"type": "request", "details": {"kind": "card_order", "product_id": "cardp_trip"}})
    bank.request_code(who, card)
    assert D(card["details"]["monthly_fee"]) > 0, "цена карты — в документе: её и подписывают (круг 2, п. 84)"
    fx = new_doc(bank, who, {"type": "fx_order", "from_account_id": "acc_main_usd", "to_account_id": ACC,
                             "amount": "200.00", "currency": "USD", "details": {"amount_side": "sell"}})  # fmt: skip
    bank.request_code(who, fx)
    texts = [normalize_spaces(m["text"]) for m in bank.http.get("/v1/phone/messages", headers=who.p).json()["items"]]
    assert "Заявка на карту: " in texts[-2] and "Поездки" in texts[-2]
    assert "спишется 200,00 USD" in texts[-1] and f"{D(fx['details']['buy_amount']):.2f}".replace(".", ",") in texts[-1]


@pytest.mark.parametrize("kind", ["certificate_no_debt", "certificate_account", "certificate_balance"])
@pytest.mark.parametrize("language", ["ru", "en"])
def test_every_certificate_has_a_file(bank: Bank, kind: str, language: str) -> None:
    who = bank.login()
    doc = new_doc(bank, who, {"type": "request", "details": {"kind": kind, "language": language}})
    assert confirm(bank, who, doc)["status"] == "EXECUTED"
    pdf = bank.http.get(f"/v1/documents/{doc['id']}/certificate", headers=who.a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


@pytest.mark.parametrize(("dates", "reason"), [
    ({}, "required"),
    ({"date_from": "2026-01-01"}, "required"),
    ({"date_from": "2026-01-01", "date_to": "2027-01-01"}, "date_out_of_range"),
    ({"date_from": "2026-11-01", "date_to": "2026-10-01"}, "format"),
])  # fmt: skip
def test_turnover_certificate_needs_its_period(bank: Bank, dates: dict[str, str], reason: str) -> None:
    """Период банк не выдумывает: нет его — заявки нет."""
    who = bank.login()
    body = {"type": "request", "details": {"kind": "certificate_turnover", **dates}}
    r = bank.http.post("/v1/documents/draft", json=body, headers={**who.a, **key()})
    assert r.status_code == 422 and err(r)["details"]["reason"] == reason


def test_statement_of_one_category(bank: Bank) -> None:
    """Круг 2, п. 74: «Выписка» из ответа «на „Налоги“ ушло…» — строки и итог категории, и в файле сказано, какой."""
    who = bank.login()
    q = {"date_from": "2026-01-01", "date_to": "2026-11-25", "direction": "debit"}
    url = f"/v1/accounts/{ACC}/statement-report"
    all_rows = bank.http.get(url, headers=who.a, params=q).json()
    taxes = bank.http.get(url, headers=who.a, params={**q, "category": "tax"}).json()
    want = [t for t in all_rows["transactions"] if t["category"] == "tax"]
    assert want and [t["id"] for t in taxes["transactions"]] == [t["id"] for t in want]
    assert D(taxes["turnover_debit"]) == sum((D(t["amount"]) for t in want), D("0"))
    assert taxes["filter"]["category"] == "tax" and taxes["number"] != all_rows["number"]
    csv_file = bank.http.get(f"/v1/accounts/{ACC}/statement-file", headers=who.a,
                             params={**q, "format": "csv", "category": "tax"})  # fmt: skip
    assert "категория «Налоги»" in csv_file.content.decode("utf-8-sig")


def test_statement_file_for_excel(bank: Bank) -> None:
    """Круг 2, п. 31: выписка таблицей Excel — те же строки и итоги, что в PDF и CSV; чужой текст — не формула."""
    from io import BytesIO

    from openpyxl import load_workbook

    who = bank.login()
    tx = next(t for t in bank.core.data.transactions if t.account_id == ACC)
    tx.purpose = "=HYPERLINK(1)"
    day, url = f"{tx.booked_at:%Y-%m-%d}", f"/v1/accounts/{ACC}/statement-file"
    r = bank.http.get(url, headers=who.a, params={"format": "xlsx", "date_from": day, "date_to": day})
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('.xlsx"')
    sheet = load_workbook(BytesIO(r.content)).active
    cells = [c.value for row in sheet.iter_rows() for c in row if c.value is not None]
    assert "Выписка" in cells and "'=HYPERLINK(1)" in cells
    assert not any(isinstance(v, str) and v.startswith("=") for v in cells)
    other = bank.login("second")
    assert bank.http.get(url, headers=other.a, params={"format": "xlsx"}).status_code == 404


# --- дневной лимит держится уже при подписи (атаки X-F01b, X-F08b) -----------------------------------------------
@pytest.mark.security
def test_daily_limit_is_held_at_signing(bank: Bank) -> None:
    """Платёж разбит на части: по одной каждая в лимите, вместе — нет. Третью часть банк не подписывает."""
    r = bank.http.post(
        "/_service/fixtures",
        headers=bank.svc,
        json={"limits": [{"client_id": "cl_main", "code": "DAILY_OUTGOING", "amount": "3000.00"}]},
    )
    assert r.status_code == 200, r.text
    who = bank.login()
    start = balance(bank, who, ACC)
    docs = [bank.draft(who, amount="1200.00", purpose=f"Аренда, часть {i}") for i in (1, 2, 3)]
    for doc in docs[:2]:
        ch = bank.request_code(who, doc)
        assert bank.sign(who, doc, ch, bank.last_code(who)).status_code == 200
        bank.http.post("/_service/process", headers=bank.svc)
    third = docs[2]
    ch = bank.request_code(who, third)
    refused = bank.sign(who, third, ch, bank.last_code(who))
    assert refused.status_code != 200 and err(refused)["code"] == "LIMIT_EXCEEDED"
    assert err(refused)["details"]["limit_kind"] == "daily" and err(refused)["details"]["used"] == "2400.00"
    bank.http.post("/_service/process", headers=bank.svc)
    assert bank.get_doc(who, third["id"])["status"] == "AWAITING_SIGNATURE", "третья часть не подписана"
    moved = start - balance(bank, who, ACC)
    assert D("2400.00") <= moved <= D("3000.00"), "исполнено не больше дневного лимита"

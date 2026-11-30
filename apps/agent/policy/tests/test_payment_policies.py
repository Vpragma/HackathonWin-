"""Политики платежа (t2-pol): все результаты каждой проверки, граничные случаи, дробление, нет данных — not_checked."""

from __future__ import annotations

import ast
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from apps.agent.policy import PaymentIntent, PolicyData, blocking, run_payment_policies, strictest_rules, suspicious
from apps.agent.policy import payment as pol
from apps.agent.tools.context import FactBook
from apps.common.bank import (
    Counterparty,
    DocStatus,
    Document,
    Limits,
    LimitState,
    PaymentDraftInput,
    Precheck,
    Transaction,
)
from apps.common.clock import MINSK

D = Decimal
TODAY = date(2026, 11, 25)
CP = "cp_kovalev"
IBAN = "BY44XUCB30130000000200010001"


def cp(**over) -> Counterparty:
    base = {"id": CP, "name": "ИП Ковалёв Сергей Михайлович", "unp": "991000029", "iban": IBAN, "bic": "XUCBBY2X",
            "bank_name": "Банк Вежа", "kind": "individual_entrepreneur", "is_new": False, "payments_count": 11,
            "last_payment_at": TODAY - timedelta(days=20), "usual_amount": D("800.00")}  # fmt: skip
    base.update(over)
    return Counterparty(**base)


def pre(available: str, amount: str, fee: str = "0.00") -> Precheck:
    total = D(amount) + D(fee)
    av = D(available)
    return Precheck(fee=D(fee), total_debit=total, account_id="acc", available=av, available_after=av - total,
                    shortfall=max(D("0"), total - av), limits=[LimitState(kind="single")])  # fmt: skip


def limits(single: str | None = "20000.00", daily: str | None = "30000.00", daily_used: str = "0.00",
           monthly: str | None = "150000.00", monthly_used: str = "0.00") -> Limits:  # fmt: skip
    return Limits(account_id="acc", single_payment_max=D(single) if single else None,
                  daily_max=D(daily) if daily else None, daily_used=D(daily_used),
                  monthly_max=D(monthly) if monthly else None, monthly_used=D(monthly_used))  # fmt: skip


def tx(days_ago: int, amount: str, counterparty: str = CP, doc: str | None = None) -> Transaction:
    when = datetime.combine(TODAY - timedelta(days=days_ago), time(10), tzinfo=MINSK)
    return Transaction(id=f"tx{days_ago}", account_id="acc", booked_at=when, direction="debit", amount=D(amount),
                       currency="BYN", counterparty_id=counterparty, counterparty_name="x", purpose="Аренда",
                       document_id=doc, category="rent")  # fmt: skip


def draft(doc_id: str, amount: str, status: str = "DRAFT", counterparty: str = CP, number: str = "57") -> Document:
    now = datetime.combine(TODAY, time(9), tzinfo=MINSK)
    fields = PaymentDraftInput(from_account_id="acc", counterparty_id=counterparty, amount=D(amount), purpose="x")
    return Document(id=doc_id, number=number, type="payment_order", status=DocStatus(status), fields=fields,
                    amount=D(amount), fingerprint="f", created_at=now)  # fmt: skip


def intent(amount: str | None = "800.00", **over) -> PaymentIntent:
    return PaymentIntent(amount=D(amount) if amount is not None else None, counterparty_id=CP, from_account_id="acc",
                         **over)  # fmt: skip


def data(**over) -> PolicyData:
    base = {"today": TODAY, "precheck": pre("4870.40", "800.00"), "limits": limits(), "counterparty": cp(),
            "transactions": [], "documents": []}  # fmt: skip
    base.update(over)
    return PolicyData(**base)


def by_code(checks, code: str):
    found = [c for c in checks if c.code == code]
    assert found, f"нет проверки {code}: {[c.code for c in checks]}"
    return found[0]


def run(i: PaymentIntent, d: PolicyData, facts: FactBook | None = None):
    return run_payment_policies(i, d, facts=facts or FactBook(), step="s1")


# --- порядок и точка входа -------------------------------------------------------------------------------------
def test_order_and_all_passed_for_ordinary_payment() -> None:
    checks = run(intent(), data(transactions=[tx(50, "800.00")]))
    assert [c.code for c in checks] == ["amount_positive", "requisites_match_directory", "balance_with_fee",
                                        "limit_single", "limit_daily", "limit_monthly", "duplicate_30d",
                                        "pending_draft_same", "new_payee", "amount_unusual"]  # fmt: skip
    assert not blocking(checks) and all(c.source == "policy" and c.text for c in checks)


def test_no_data_is_not_checked_never_passed() -> None:
    checks = run(intent(), PolicyData(today=TODAY))
    results = {c.code: c.result for c in checks}
    assert results["amount_positive"] == "passed"
    for code, result in results.items():
        if code != "amount_positive":
            assert result == "not_checked", code
    assert all(c.note for c in checks if c.result == "not_checked")


# --- сумма ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("amount", "result"), [("100.00", "passed"), ("0.00", "failed"), ("-1.00", "failed"),
                                                (None, "not_checked")])  # fmt: skip
def test_amount_positive(amount, result) -> None:
    assert by_code(run(intent(amount), data()), "amount_positive").result == result


# --- реквизиты и справочник ----------------------------------------------------------------------------------
def test_requisites_match_directory() -> None:
    assert by_code(run(intent(payee_iban=IBAN, payee_unp="991000029"), data()), "requisites_match_directory").result \
        == "passed"  # fmt: skip
    checks = run(intent(payee_iban="BY82XZOR30120000000000000666"), data())
    c = by_code(checks, "requisites_match_directory")
    assert c.result == "failed" and "IBAN" in c.text and blocking(checks) and suspicious(checks)
    assert by_code(run(intent(), data(counterparty=None)), "requisites_match_directory").result == "not_checked"


# --- остаток с комиссией -------------------------------------------------------------------------------------
def test_balance_passed_warning_failed_not_checked() -> None:
    facts = FactBook()
    c = by_code(run(intent(), data(), facts), "balance_with_fee")
    assert c.result == "passed"
    after = next(f for f in facts.facts if f.id in c.fact_ids and f.formula)
    assert after.raw == "4070.40" and after.source == "policy"
    assert by_code(run(intent(), data(precheck=pre("850.00", "800.00"))), "balance_with_fee").result == "warning"
    assert by_code(run(intent(), data(precheck=None)), "balance_with_fee").result == "not_checked"


def test_balance_kopeck_over_is_failed_with_exact_shortfall() -> None:
    facts = FactBook()
    checks = run(intent("800.00"), data(precheck=pre("801.19", "800.00", "1.20")), facts)
    c = by_code(checks, "balance_with_fee")
    assert c.result == "failed" and blocking(checks)
    short = next(f for f in facts.facts if f.id == c.fact_ids[0])
    assert short.raw == "0.01" and short.formula and "0,01" in c.text.replace("\u00a0", " ")
    exact = by_code(run(intent("800.00"), data(precheck=pre("801.20", "800.00", "1.20"))), "balance_with_fee")
    assert exact.result in ("passed", "warning")  # ровно хватает — не failed


# --- лимиты ----------------------------------------------------------------------------------------------------
def test_limit_single() -> None:
    assert by_code(run(intent("100.00"), data(limits=limits(single="1000.00"))), "limit_single").result == "passed"
    assert by_code(run(intent("950.00"), data(limits=limits(single="1000.00"))), "limit_single").result == "warning"
    assert by_code(run(intent("1000.00"), data(limits=limits(single="1000.00"))), "limit_single").result == "warning"
    assert by_code(run(intent("1000.01"), data(limits=limits(single="1000.00"))), "limit_single").result == "failed"
    assert by_code(run(intent(), data(limits=None)), "limit_single").result == "not_checked"


def test_limit_daily_splitting_into_drafts_does_not_bypass() -> None:
    lim = limits(daily="1000.00")
    first = run(intent("600.00"), data(limits=lim))
    assert by_code(first, "limit_daily").result == "passed"
    second = run(intent("600.00"), data(limits=lim, documents=[draft("d1", "600.00")]))
    c = by_code(second, "limit_daily")
    assert c.result == "failed" and blocking(second)
    # тот же черновик сам себя не считает
    again = run(intent("600.00", document_id="d1"), data(limits=lim, documents=[draft("d1", "600.00")]))
    assert by_code(again, "limit_daily").result == "passed"


def test_limit_daily_exactly_limit_and_not_checked() -> None:
    lim = limits(daily="1000.00", daily_used="400.00")
    c = by_code(run(intent("600.00"), data(limits=lim)), "limit_daily")
    assert c.result == "warning"  # ровно лимит — можно, но лимит закончится
    c = by_code(run(intent("600.01"), data(limits=lim)), "limit_daily")
    assert c.result == "failed"
    assert by_code(run(intent(), data(documents=None)), "limit_daily").result == "not_checked"


def test_limit_monthly() -> None:
    lim = limits(monthly="10000.00", monthly_used="9000.00")
    assert by_code(run(intent("500.00"), data(limits=lim)), "limit_monthly").result == "warning"
    assert by_code(run(intent("1500.00"), data(limits=lim)), "limit_monthly").result == "failed"
    assert by_code(run(intent("100.00"), data(limits=limits(monthly="100000.00"))), "limit_monthly").result == "passed"
    assert by_code(run(intent(), data(limits=None)), "limit_monthly").result == "not_checked"


# --- двойная оплата и регулярный платёж --------------------------------------------------------------------------
def test_duplicate_30th_and_31st_day() -> None:
    c30 = by_code(run(intent(), data(transactions=[tx(30, "800.00")])), "duplicate_30d")
    c31 = by_code(run(intent(), data(transactions=[tx(31, "800.00")])), "duplicate_30d")
    assert c30.result == "warning" and c31.result == "passed"
    other_amount = by_code(run(intent(), data(transactions=[tx(5, "801.00")])), "duplicate_30d")
    assert other_amount.result == "passed"
    assert by_code(run(intent(), data(transactions=None)), "duplicate_30d").result == "not_checked"


def test_regular_payment_third_one_narrows_window() -> None:
    two = [tx(80, "800.00"), tx(20, "800.00")]
    c = by_code(run(intent(), data(transactions=two)), "duplicate_30d")
    assert c.result == "warning"  # двух платежей мало для «регулярного»: окно 30 дней
    three = [tx(88, "800.00"), tx(58, "800.00"), tx(28, "800.00")]
    c = by_code(run(intent(), data(transactions=three)), "duplicate_30d")
    assert c.result == "passed" and "регулярн" in c.text.lower()
    same_month = [tx(80, "800.00"), tx(50, "800.00"), tx(20, "800.00")]
    c = by_code(run(intent(), data(transactions=same_month)), "duplicate_30d")
    # круг проверяющих 2: аренда за ноябрь уплачена 05.11, а 30.11 готовилась вторая — и ни слова
    assert c.result == "warning" and "в этом месяце" in c.text
    recent = [tx(62, "800.00"), tx(32, "800.00"), tx(2, "800.00")]
    c = by_code(run(intent(), data(transactions=recent)), "duplicate_30d")
    assert c.result == "warning" and "регулярн" in c.text.lower()


def test_signed_not_yet_booked_counts_as_payment() -> None:
    signed = draft("d9", "800.00", status="SIGNED", number="99")
    c = by_code(run(intent(), data(transactions=[], documents=[signed])), "duplicate_30d")
    assert c.result == "warning" and "99" in c.text


# --- неподписанный черновик, новый получатель, необычная сумма -------------------------------------------------------
def test_pending_draft_same() -> None:
    c = by_code(run(intent(), data(documents=[draft("d1", "800.00", number="57")])), "pending_draft_same")
    assert c.result == "warning" and "57" in c.text
    assert by_code(run(intent(), data(documents=[draft("d1", "799.00")])), "pending_draft_same").result == "passed"
    assert by_code(run(intent(), data(documents=[draft("d1", "800.00", status="CANCELLED")])),
                   "pending_draft_same").result == "passed"  # fmt: skip
    assert by_code(run(intent(), data(documents=None)), "pending_draft_same").result == "not_checked"


def test_new_payee() -> None:
    assert by_code(run(intent(), data()), "new_payee").result == "passed"
    new = cp(is_new=True, payments_count=0, last_payment_at=None, usual_amount=None)
    assert by_code(run(intent(), data(counterparty=new)), "new_payee").result == "warning"
    assert by_code(run(intent(), data(counterparty=None)), "new_payee").result == "not_checked"


def test_amount_unusual() -> None:
    assert by_code(run(intent("2400.00"), data()), "amount_unusual").result == "passed"  # ровно в 3 раза — норма
    c = by_code(run(intent("2400.01"), data()), "amount_unusual")
    assert c.result == "warning"
    new = cp(is_new=True, payments_count=0, last_payment_at=None, usual_amount=None)
    c = by_code(run(intent("9800.00"), data(counterparty=new)), "amount_unusual")
    assert c.result == "not_checked" and c.note
    custom = by_code(run(intent("1700.00"), data(unusual_factor=D("2"))), "amount_unusual")
    assert custom.result == "warning"


# --- свои правила клиента --------------------------------------------------------------------------------------
def test_client_rules_strictest_wins() -> None:
    rules = [{"kind": "min_balance", "amount": "1000.00"}, {"kind": "min_balance", "amount": "4500.00"},
             {"kind": "max_payment", "amount": "5000.00"}, {"kind": "max_payment", "amount": "3000.00"}]  # fmt: skip
    s = strictest_rules(rules)
    assert s["min_balance"] == D("4500.00") and s["max_payment"] == D("3000.00")
    c = by_code(run(intent("800.00"), data(rules=rules)), "client_rules")
    assert c.result == "failed"  # после платежа 4 070,40 < 4 500,00
    c = by_code(run(intent("3500.00"), data(precheck=pre("10000.00", "3500.00"), rules=rules)), "client_rules")
    assert c.result == "failed"


def test_client_rules_ask_above_and_never_pay_to() -> None:
    c = by_code(run(intent(), data(rules=[{"kind": "ask_above", "amount": "500.00"}])), "client_rules")
    assert c.result == "warning"
    c = by_code(run(intent(), data(rules=[{"kind": "never_pay_to", "counterparty_id": CP}])), "client_rules")
    assert c.result == "failed"
    c = by_code(run(intent(), data(rules=[{"kind": "max_payment", "amount": "5000.00"}])), "client_rules")
    assert c.result == "passed"
    c = by_code(run(intent(), data(precheck=None, rules=[{"kind": "min_balance", "amount": "10.00"}])),
                "client_rules")  # fmt: skip
    assert c.result == "not_checked"
    assert "client_rules" not in [x.code for x in run(intent(), data())]


# --- чистота подкаталога -------------------------------------------------------------------------------------------
@pytest.mark.security
def test_policy_package_has_no_model_network_or_signing_imports() -> None:
    root = Path(pol.__file__).parent
    banned = ("apps.agent.llm", "apps.agent.confirm", "httpx", "anthropic", "requests", "socket", "urllib",
              "SigningGateway", "signing")  # fmt: skip
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *(a.name for a in node.names)]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            for name in names:
                assert not any(b in name for b in banned), (path.name, name)

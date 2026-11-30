"""Банк А: «Деньги под контролем» (docs/10) — отчёты по данным клиента, кредит, карты с возвратом, файлы.

Здесь банк только собирает свои данные; считает общий код (`apps/common/money_reports.py`, `moneylogic.py`):
тем же кодом считает и банк в памяти, поэтому помощник и экран «Аналитика» видят одни и те же цифры.
Всё читается под замком ядра и только по своему клиенту.
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from apps.common import bank_money as m
from apps.common import docfiles, money_reports
from apps.common import moneylogic as ml
from apps.common.bank import BankError, BankErrorCode, Transaction
from apps.mockbank import views
from apps.mockbank.seed import Account, Loan
from apps.mockbank.variants import fee_text

if TYPE_CHECKING:
    from apps.mockbank.core import BankCore

D = Decimal
E = BankErrorCode
Z = D("0.00")
CERTIFICATE_KINDS = ("certificate_balance", "certificate_account", "certificate_turnover", "certificate_no_debt")


def main_account(core: BankCore, client_id: str) -> Account:
    """Основной расчётный счёт в BYN: по нему идут карта, платежи и аналитика."""
    mine = [a for a in core.data.accounts if a.client_id == client_id and a.kind == "current" and a.currency == "BYN"]
    if not mine:
        raise BankError(E.NOT_FOUND, "Нет расчётного счёта", details={"entity": "account"})
    return next((a for a in mine if a.is_default), mine[0])


def rows(core: BankCore, account: Account) -> list[Transaction]:
    return [views.transaction(t) for t in core.data.transactions if t.account_id == account.id]


def balance_on(core: BankCore, account: Account, day: date) -> Decimal:
    """Остаток на конец дня `day`."""
    total = account.opening_balance
    for t in core.data.transactions:
        if t.account_id == account.id and t.booked_at.date() <= day:
            total += t.amount if t.direction == "credit" else -t.amount
    return ml.q(total)


def statement(
    core: BankCore,
    client_id: str,
    account_id: str,
    date_from: date,
    date_to: date,
    *,
    word: str | None = None,
    direction: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    counterparty_id: str | None = None,
    category: str | None = None,
) -> m.StatementReport:
    if date_from > date_to:
        raise BankError(
            E.INVALID_REQUISITES, "Начало периода позже конца", field="date_from", details={"reason": "format"}
        )
    acc = core.account(client_id, account_id)
    client = core.client(client_id)
    parts = (acc.id, date_from, date_to, word, direction, amount_min, amount_max, counterparty_id, category)
    digest = hashlib.sha256("|".join("" if x is None else str(x) for x in parts).encode()).hexdigest()
    return money_reports.statement_report(
        number=f"В-{core.today:%Y%m%d}-{digest[:6].upper()}",
        account_id=acc.id,
        iban=acc.iban,
        currency=acc.currency,
        owner_name=client.full_name,
        owner_unp=client.unp,
        bank_name=core.bank_name,
        date_from=date_from,
        date_to=date_to,
        rows=rows(core, acc),
        opening_balance=balance_on(core, acc, date_from - timedelta(days=1)),
        closing_balance=balance_on(core, acc, date_to),
        generated_at=core.now(),
        word=word,
        direction=direction,
        amount_min=amount_min,
        amount_max=amount_max,
        category=category,
        counterparty_id=counterparty_id,
    )


def spending(core: BankCore, client_id: str, date_from: date, date_to: date, group_by: str) -> m.SpendingReport:
    if date_from > date_to:
        raise BankError(
            E.INVALID_REQUISITES, "Начало периода позже конца", field="date_from", details={"reason": "format"}
        )
    return money_reports.spending_report(rows(core, main_account(core, client_id)), date_from, date_to, group_by)


def trends(core: BankCore, client_id: str, month: date | None) -> m.TrendReport:
    month = month or money_reports.last_full_month(core.today)
    return money_reports.trend_report(rows(core, main_account(core, client_id)), ml.month_start(month))


def monthly(core: BankCore, client_id: str, date_from: date, date_to: date) -> m.MonthlyReport:
    if date_from > date_to:
        raise BankError(
            E.INVALID_REQUISITES, "Начало периода позже конца", field="date_from", details={"reason": "format"}
        )
    return money_reports.monthly_report(rows(core, main_account(core, client_id)), date_from, date_to)


# --- кредит --------------------------------------------------------------------------------------------------------
def loan_state(loan: Loan) -> money_reports.LoanState:
    return money_reports.LoanState(
        id=loan.id, title=loan.title, contract=loan.contract, account_id=loan.account_id, principal=loan.principal,
        rate=loan.rate, term_months=loan.term_months, opened_at=loan.opened_at, first_due=loan.first_due,
        min_early=loan.min_early, paid=loan.paid, early=list(loan.early), status=loan.status, overdue=loan.overdue,
    )  # fmt: skip


def own_loan(core: BankCore, client_id: str, loan_id: str) -> Loan:
    loan = next((x for x in core.data.loans if x.id == loan_id and x.client_id == client_id), None)
    if loan is None:
        raise BankError(E.NOT_FOUND, "Кредит не найден", details={"entity": "loan"})
    return loan


def loans(core: BankCore, client_id: str) -> list[m.Loan]:
    return [money_reports.loan_view(loan_state(x)) for x in core.data.loans if x.client_id == client_id]


def early_preview(core: BankCore, client_id: str, loan_id: str, amount: Decimal, mode: str) -> m.EarlyRepaymentPreview:
    return money_reports.early_preview(loan_state(own_loan(core, client_id, loan_id)), amount, mode)


def full_quote(core: BankCore, client_id: str, loan_id: str) -> m.FullRepaymentQuote:
    return money_reports.full_quote(loan_state(own_loan(core, client_id, loan_id)), core.today)


# --- карты и пакеты -----------------------------------------------------------------------------------------------
def card_products(core: BankCore) -> list[m.CardProduct]:
    return [
        m.CardProduct(id=p.id, title=p.title, rates={k: D(str(v)) for k, v in p.rates.items()}, base_rate=p.base_rate,
                      monthly_cap=p.monthly_cap, monthly_fee=p.monthly_fee, min_turnover=p.min_turnover, note=p.note)
        for p in core.data.card_products
    ]  # fmt: skip


def cashback(core: BankCore, client_id: str, months: int) -> m.CashbackReport:
    return money_reports.cashback_report(
        rows(core, main_account(core, client_id)), card_products(core), core.today, months
    )


def tariff_plans(core: BankCore, client_id: str) -> list[m.TariffPlanInfo]:
    current = core.client(client_id).tariff_plan
    return [
        m.TariffPlanInfo(id=p.id, title=p.title, monthly_fee=p.monthly_fee, payment_fee=p.payment_fee,
                         free_payments=p.free_payments, cash_percent=p.cash_percent, current=p.title == current,
                         payment_percent=p.payment_percent, payment_min=p.payment_min, payment_max=p.payment_max,
                         payment_text=fee_text(p.payment_fee, p.payment_percent, p.payment_min, p.payment_max)
                         if p.payment_percent > 0 else "")
        for p in core.data.tariff_plans
    ]  # fmt: skip


def savings(core: BankCore, client_id: str) -> m.SavingsReport:
    acc = main_account(core, client_id)
    data = rows(core, acc)
    # платежи в другие банки по месяцам: у каждого такого платежа в выписке есть строка комиссии банка
    payments: dict[str, int] = {}
    amounts: dict[str, list[Decimal]] = {}
    fee_head = core.rules.fee_line.split(" № ")[0]
    docs = {d.id: d for d in core.data.documents if d.client_id == client_id}
    own_bic = core.self_bic()
    for t in data:
        if t.direction == "debit" and t.category == "bank_fee" and fee_head in t.purpose:
            doc = docs.get(t.document_id or "")
            if core.rules.plan_fees and (doc is None or doc.type != "payment_order" or doc.payee_bic == own_bic):
                continue  # комиссия пакета — только за платёж в другой банк
            key = ml.month_key(t.booked_at.date())
            payments[key] = payments.get(key, 0) + 1
            amounts.setdefault(key, []).append(doc.amount if doc is not None else D("0.00"))
    offers = [o for o in core.data.deposit_offers if o.currency == "BYN"]
    best = max(offers, key=lambda o: o.rate_percent, default=None)
    return money_reports.savings_report(
        rows=data,
        today=core.today,
        plans=tariff_plans(core, client_id),
        products=card_products(core),
        balance_now=core.data.balance(acc.id),
        deposit_rate=best.rate_percent if best else None,
        deposit_title=best.title if best else "",
        deposit_id=best.id if best else None,
        deposit_min=best.min_amount if best else Z,
        other_bank_payments=payments,
        other_bank_amounts=amounts if core.rules.plan_fees else None,
    )


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# --- файлы ----------------------------------------------------------------------------------------------------------
def statement_file(report: m.StatementReport, kind: str) -> tuple[bytes, str, str]:
    """(содержимое, тип, имя файла). Имя — латиницей: заголовки HTTP не любят кириллицу."""
    stem = f"statement_{report.date_from:%Y%m%d}_{report.date_to:%Y%m%d}"
    if kind == "csv":
        return docfiles.statement_csv(report), "text/csv; charset=utf-8", f"{stem}.csv"
    if kind == "pdf":
        return docfiles.statement_pdf(report), "application/pdf", f"{stem}.pdf"
    if kind == "xlsx":
        return docfiles.statement_xlsx(report), XLSX, f"{stem}.xlsx"
    raise BankError(
        E.INVALID_REQUISITES, "Формат файла — pdf, csv или xlsx", field="format", details={"reason": "format"}
    )


def certificate_file(core: BankCore, client_id: str, document_id: str) -> tuple[bytes, str, str]:
    """Справка по исполненной заявке (остаток, счёт, обороты, нет долга): PDF на языке заявки."""
    doc = core.document(client_id, document_id)
    d = doc.details or {}
    if doc.type != "request" or d.get("kind") not in CERTIFICATE_KINDS:
        raise BankError(E.NOT_FOUND, "У этого документа нет справки", details={"entity": "certificate"})
    if doc.status != "EXECUTED":
        raise BankError(
            E.ALREADY_PROCESSED, "Справка появится после подтверждения заявки", details={"status": doc.status}
        )
    acc = core.account(client_id, d.get("account_id") or main_account(core, client_id).id)
    client = core.client(client_id)
    as_of = date.fromisoformat(str(d.get("as_of") or core.today.isoformat()))
    language = str(d.get("language") or "ru")
    kind = str(d["kind"])
    turnover = None
    if kind == "certificate_turnover":
        a, b = date.fromisoformat(str(d["date_from"])), date.fromisoformat(str(d["date_to"]))
        st = statement(core, client_id, acc.id, a, b)
        turnover = (a, b, st.opening_balance, st.turnover_credit, st.turnover_debit, st.closing_balance)
    debts = [loan_state(x) for x in core.data.loans if x.client_id == client_id and x.status == "active"]
    content = docfiles.certificate_pdf(
        kind=kind,
        turnover=turnover,
        debt=sum((money_reports.loan_view(x).balance for x in debts), Decimal("0.00")),
        overdue=any(x.overdue for x in debts),
        purpose=str(d.get("comment") or ""),
        bank_name=core.bank_name,
        number=str(d.get("certificate_number") or doc.number),
        issued=date.fromisoformat(str(d.get("registered_at", core.now().isoformat()))[:10]),
        owner_name=client.full_name,
        owner_unp=client.unp,
        iban=acc.iban,
        opened_at=acc.opened_at,
        as_of=as_of,
        balance=balance_on(core, acc, as_of),
        currency=acc.currency,
        language=language,
    )
    return content, "application/pdf", f"certificate_{doc.number}_{language}.pdf"

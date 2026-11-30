"""Сборка отчётов «Деньги под контролем» из данных банка: одна реализация для имитации банка и банка в памяти.

Вход — строки выписки по контракту (`bank.Transaction`) и справочники; выход — модели из `bank_money.py`.
Вся арифметика — в `moneylogic.py` на Decimal. Здесь нет ни модели, ни сети, ни состояния.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from apps.common import moneylogic as ml
from apps.common.bank import BankError, BankErrorCode, Transaction
from apps.common.bank_money import (
    CardProduct,
    CashbackLine,
    CashbackOffer,
    CashbackReport,
    EarlyRepaymentPreview,
    FullRepaymentQuote,
    Loan,
    LoanPayment,
    MonthlyFlow,
    MonthlyReport,
    MonthSummary,
    SavingFinding,
    SavingsReport,
    SpendingGroup,
    SpendingReport,
    SpendingTrend,
    StatementFilter,
    StatementReport,
    TariffPlanInfo,
    TrendReport,
)

D = Decimal
Z = D("0.00")
MIN_PURCHASES_FOR_CASHBACK = 12  # меньше покупок по карте за период — расчёт называем ненадёжным
SAVINGS_DAYS = 90

ALLOWED_GROUPS = ("category", "counterparty", "month", "season")
OWN_CHOICE = frozenset({"groceries", "cafe", "fuel", "transport", "travel", "telecom", "ads", "cash", "fees", "other"})
EARLY_MODES = ("reduce_payment", "reduce_term", "full")


def _day(tr: Transaction) -> date:
    return tr.booked_at.date()


def in_period(rows: Iterable[Transaction], date_from: date, date_to: date) -> list[Transaction]:
    return [t for t in rows if date_from <= _day(t) <= date_to]


# --- выписка -------------------------------------------------------------------------------------------------------
def statement_report(
    *,
    number: str,
    account_id: str,
    iban: str,
    currency: Any,
    owner_name: str,
    owner_unp: str,
    bank_name: str,
    date_from: date,
    date_to: date,
    rows: Sequence[Transaction],
    opening_balance: Decimal,
    closing_balance: Decimal,
    generated_at: datetime,
    word: str | None = None,
    direction: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    counterparty_id: str | None = None,
    category: str | None = None,
) -> StatementReport:
    """`rows` — все операции счёта за период. Остатки — по всему счёту; обороты и сводка — по отобранным строкам."""
    period = sorted(in_period(rows, date_from, date_to), key=lambda t: (t.booked_at, t.id))
    period = [t for t in period if not category or (t.category or "other") == category]
    picked = ml.filter_rows(
        period, word=word or None, direction=direction, amount_min=amount_min, amount_max=amount_max,
        counterparty_id=counterparty_id or None,
    )  # fmt: skip
    t = ml.totals(picked)
    lines = ml.by_month(picked, date_from, date_to)
    return StatementReport(
        number=number,
        account_id=account_id,
        iban=iban,
        currency=currency,
        owner_name=owner_name,
        owner_unp=owner_unp,
        bank_name=bank_name,
        date_from=date_from,
        date_to=date_to,
        opening_balance=ml.q(opening_balance),
        closing_balance=ml.q(closing_balance),
        turnover_credit=t.credit,
        turnover_debit=t.debit,
        count=t.count,
        filter=StatementFilter(word=(word or None), direction=direction, amount_min=amount_min,  # type: ignore[arg-type]
                               amount_max=amount_max, category=category or None),  # fmt: skip
        months=[
            MonthSummary(
                month=m.month, credit=m.credit, debit=m.debit, credit_count=m.credit_count, debit_count=m.debit_count
            )
            for m in lines
        ],
        months_without_credit=ml.months_without(lines, "credit"),
        months_without_debit=ml.months_without(lines, "debit"),
        matched_counterparties=ml.similar_counterparties(picked, word) if word else [],
        transactions=list(picked),
        generated_at=generated_at,
    )


# --- расходы -------------------------------------------------------------------------------------------------------
def spending_report(rows: Iterable[Transaction], date_from: date, date_to: date, group_by: str) -> SpendingReport:
    if group_by not in ("category", "counterparty", "month", "season"):
        raise BankError(BankErrorCode.INVALID_REQUISITES, "Неизвестная группировка", field="group_by",
                        details={"reason": "format", "allowed": list(ALLOWED_GROUPS)})  # fmt: skip
    spend = ml.expenses(in_period(rows, date_from, date_to))
    groups, total = ml.group_rows(spend, group_by)  # type: ignore[arg-type]
    return SpendingReport(
        date_from=date_from,
        date_to=date_to,
        group_by=group_by,  # type: ignore[arg-type]
        total=total,
        count=len(spend),
        groups=[
            SpendingGroup(key=g.key, amount=g.amount, count=g.count, share_percent=g.share_percent) for g in groups
        ],
    )


def last_full_month(today: date) -> date:
    return ml.add_months(ml.month_start(today), -1)


def trend_report(rows: Iterable[Transaction], month: date) -> TrendReport:
    found = ml.trends(list(rows), month)
    return TrendReport(
        month=ml.month_key(month),
        trends=[
            SpendingTrend(
                key=t.key,
                current=t.current,
                usual=t.usual,
                diff=t.diff,
                diff_percent=int(t.diff_percent) if t.diff_percent is not None else None,
                direction=t.direction,
            )  # fmt: skip
            for t in found
        ],
    )


def monthly_report(rows: Iterable[Transaction], date_from: date, date_to: date) -> MonthlyReport:
    period = in_period(rows, date_from, date_to)
    box: dict[str, MonthlyFlow] = {
        key: MonthlyFlow(month=key, income=Z, expenses=Z, by_category={})
        for key in ml.months_between(date_from, date_to)
    }
    spend_ids = {id(t) for t in ml.expenses(period)}
    for tr in period:
        flow = box[ml.month_key(_day(tr))]
        key = ml.spend_key(tr)
        if tr.direction == "credit":
            if key == "income":
                flow.income = ml.q(flow.income + tr.amount)
        elif id(tr) in spend_ids:
            flow.expenses = ml.q(flow.expenses + tr.amount)
            flow.by_category[key] = ml.q(flow.by_category.get(key, Z) + tr.amount)
    return MonthlyReport(date_from=date_from, date_to=date_to, months=[box[k] for k in sorted(box)])


# --- кредит --------------------------------------------------------------------------------------------------------
@dataclass
class LoanState:
    """Что банк хранит о кредите. График не хранится: он считается из условий и досрочных платежей."""

    id: str
    title: str
    contract: str
    account_id: str
    principal: Decimal
    rate: Decimal
    term_months: int
    opened_at: date
    first_due: date
    min_early: Decimal
    paid: int = 0
    early: list[dict] = field(
        default_factory=list
    )  # {"on": "2026-11-25", "amount": "2000.00", "mode": …, "after_paid": 14}
    status: str = "active"
    overdue: bool = False


def loan_rows(state: LoanState) -> list[ml.LoanRow]:
    """Весь график с учётом досрочных платежей: до события — прежние строки, после — пересчитанные."""
    rows = ml.loan_schedule(state.principal, state.rate, state.term_months, state.first_due)
    for event in state.early:
        after = int(event.get("after_paid", 0))
        mode = str(event.get("mode"))
        if mode == "full":
            rows = rows[:after]
            continue
        res = ml.early_repayment(rows[after:], state.rate, D(str(event["amount"])), mode)  # type: ignore[arg-type]
        rows = rows[:after] + res.rows
    return rows


def loan_view(state: LoanState) -> Loan:
    rows = loan_rows(state)
    left = rows[state.paid :]
    closed = state.status == "closed" or not left
    balance = ml.q(left[0].balance + left[0].principal) if left else Z
    interest = ml.interest_total(left)
    payments = [
        LoanPayment(
            n=r.n,
            due=r.due,
            payment=r.payment,
            principal=r.principal,
            interest=r.interest,
            balance=r.balance,
            paid=i < state.paid,
        )  # fmt: skip
        for i, r in enumerate(rows)
    ]
    return Loan(
        id=state.id,
        title=state.title,
        contract=state.contract,
        account_id=state.account_id,
        principal=state.principal,
        rate_percent=state.rate,
        term_months=state.term_months,
        opened_at=state.opened_at,
        status="closed" if closed else "active",
        overdue=state.overdue,
        balance=balance,
        interest_left=interest,
        total_left=ml.q(balance + interest),
        payments_left=len(left),
        next_payment=payments[state.paid] if left else None,
        last_due=left[-1].due if left else None,
        min_early=state.min_early,
        schedule=payments,
    )


def _open_loan(state: LoanState) -> list[ml.LoanRow]:
    left = loan_rows(state)[state.paid :]
    if state.status == "closed" or not left:
        raise BankError(BankErrorCode.ALREADY_PROCESSED, "Кредит уже погашен", details={"entity": "loan"})
    return left


def check_early_amount(state: LoanState, amount: Decimal, mode: str) -> list[ml.LoanRow]:
    """Проверки банка перед досрочным платежом: вариант, просрочка, наименьшая сумма, не больше остатка долга."""
    left = _open_loan(state)
    if mode not in ("reduce_payment", "reduce_term"):
        raise BankError(BankErrorCode.INVALID_REQUISITES, "Неизвестный вариант досрочного погашения",
                        field="details.mode", details={"reason": "format", "allowed": list(EARLY_MODES)})  # fmt: skip
    if state.overdue:
        raise BankError(BankErrorCode.INVALID_REQUISITES, "Сначала нужно погасить просроченный платёж",
                        field="details.loan_id", details={"reason": "loan_overdue"})  # fmt: skip
    balance = ml.q(left[0].balance + left[0].principal)
    if amount < state.min_early:
        raise BankError(BankErrorCode.INVALID_REQUISITES, "Сумма меньше наименьшего досрочного платежа", field="amount",
                        details={"reason": "below_minimum", "min_amount": f"{state.min_early:.2f}"})  # fmt: skip
    if amount >= balance:
        raise BankError(BankErrorCode.INVALID_REQUISITES, "Сумма не меньше остатка долга: это полное погашение",
                        field="amount", details={"reason": "above_balance", "balance": f"{balance:.2f}"})  # fmt: skip
    return left


def early_preview(state: LoanState, amount: Decimal, mode: str) -> EarlyRepaymentPreview:
    left = check_early_amount(state, ml.q(amount), mode)
    res = ml.early_repayment(left, state.rate, amount, mode)  # type: ignore[arg-type]
    return EarlyRepaymentPreview(
        loan_id=state.id,
        mode=mode,  # type: ignore[arg-type]
        amount=res.amount,
        balance_before=res.balance_before,
        balance_after=res.balance_after,
        interest_before=res.interest_before,
        interest_after=res.interest_after,
        saved=res.saved,
        payment_before=res.payment_before,
        payment_after=res.payment_after,
        last_due_before=res.last_due_before,
        last_due_after=res.last_due_after,
        payments_before=res.payments_before,
        payments_after=res.payments_after,
    )


def last_paid_due(state: LoanState) -> date:
    rows = loan_rows(state)
    return rows[state.paid - 1].due if state.paid else state.opened_at


def full_quote(state: LoanState, on: date) -> FullRepaymentQuote:
    left = _open_loan(state)
    balance = ml.q(left[0].balance + left[0].principal)
    amount = ml.full_repayment_amount(left, state.rate, last_paid_due(state), on)
    return FullRepaymentQuote(loan_id=state.id, on=on, balance=balance, interest=ml.q(amount - balance), amount=amount)


# --- карты с возвратом -----------------------------------------------------------------------------------------------
def product_rule(p: CardProduct) -> ml.CardProductRule:
    return ml.CardProductRule(p.id, p.title, {k: D(str(v)) for k, v in p.rates.items()}, p.base_rate, p.monthly_cap,
                              p.monthly_fee, p.min_turnover, p.note)  # fmt: skip


def cashback_report(
    rows: Iterable[Transaction], products: Sequence[CardProduct], today: date, months: int
) -> CashbackReport:
    """Расчёт по покупкам с карты за последние `months` полных месяцев (3, 6 или 12)."""
    if months not in (3, 6, 12):
        raise BankError(BankErrorCode.INVALID_REQUISITES, "Период расчёта — 3, 6 или 12 месяцев", field="months",
                        details={"reason": "format", "allowed": [3, 6, 12]})  # fmt: skip
    last = last_full_month(today)
    first = ml.add_months(last, -(months - 1))
    date_from, date_to = first, ml.month_end(last)
    keys = ml.months_between(date_from, date_to)
    period = in_period(rows, date_from, date_to)
    spend = ml.card_spend_by_month(period, keys)
    purchases = [t for t in period if t.direction == "debit" and t.mcc and ml.spend_key(t) != "cash"]
    offers = []
    for product in products:
        res = ml.cashback_for(product_rule(product), spend)
        offers.append(
            CashbackOffer(
                product=product,
                lines=[
                    CashbackLine(key=line.key, spend=line.spend, rate=line.rate, cashback=line.cashback)
                    for line in res.lines
                ],
                gross=res.gross,
                cashback=res.cashback,
                fee=res.fee,
                net=res.net,
                net_month=res.net_month,
                net_year=res.net_year,
                capped_months=res.capped_months,
                below_turnover_months=res.below_turnover_months,
            )
        )
    offers.sort(key=lambda o: (-o.net_year, o.product.id))
    return CashbackReport(
        months=months,
        date_from=date_from,
        date_to=date_to,
        purchases_count=len(purchases),
        purchases_total=ml.q(sum((t.amount for t in purchases), Z)),
        reliable=len(purchases) >= MIN_PURCHASES_FOR_CASHBACK,
        offers=offers,
    )


# --- находки экономии -----------------------------------------------------------------------------------------------
def savings_report(
    *,
    rows: Sequence[Transaction],
    today: date,
    plans: Sequence[TariffPlanInfo],
    products: Sequence[CardProduct],
    balance_now: Decimal,
    deposit_rate: Decimal | None,
    deposit_title: str = "",
    deposit_id: str | None = None,
    deposit_min: Decimal = Z,
    other_bank_payments: dict[str, int] | None = None,
    other_bank_amounts: dict[str, list[Decimal]] | None = None,
) -> SavingsReport:
    """Находки по операциям клиента и продуктам этого банка. У каждой — сумма за год и числа расчёта.
    Находки нет — её нет в ответе: помощник ничего не выдумывает (docs/10, раздел 2.7)."""
    date_to = today - timedelta(days=1)
    date_from = date_to - timedelta(days=SAVINGS_DAYS - 1)
    period = in_period(rows, date_from, date_to)
    findings: list[SavingFinding] = []
    full_months = [ml.month_key(ml.add_months(ml.month_start(today), -i)) for i in (3, 2, 1)]

    # 1. Пакет услуг: сколько стоил бы другой пакет при тех же операциях за три полных месяца.
    current = next((p for p in plans if p.current), None)
    if current is not None and other_bank_payments is not None:
        payments = {m: other_bank_payments.get(m, 0) for m in full_months}
        cash: dict[str, Decimal] = {}
        for tr in rows:
            if tr.direction == "debit" and ml.spend_key(tr) == "cash" and ml.month_key(_day(tr)) in full_months:
                cash[ml.month_key(_day(tr))] = cash.get(ml.month_key(_day(tr)), Z) + tr.amount
        costs = {
            p.id: ml.plan_cost(
                ml.TariffPlan(p.id, p.title, p.monthly_fee, p.payment_fee, p.free_payments, p.cash_percent,
                              p.payment_percent, p.payment_min, p.payment_max),
                payments,
                cash,
                other_bank_amounts,
            )  # fmt: skip
            for p in plans
        }
        best = min(plans, key=lambda p: (costs[p.id], p.id))
        saved = ml.q(costs[current.id] - costs[best.id])
        if best.id != current.id and saved > 0:
            findings.append(
                SavingFinding(
                    kind="tariff_plan",
                    amount_year=ml.q(saved * 4),
                    values={
                        "current_plan": current.title,
                        "best_plan": best.title,
                        "current_cost": f"{costs[current.id]:.2f}",
                        "best_cost": f"{costs[best.id]:.2f}",
                        "saved_period": f"{saved:.2f}",
                        "payments": str(sum(payments.values())),
                        "months": "3",
                    },
                    action="switch_plan",
                    action_ref=best.id,
                )
            )

    # 2. Регулярные списания одному продавцу.
    year_rows = in_period(rows, today - timedelta(days=365), date_to)
    subs = ml.subscriptions(year_rows)
    if subs:
        findings.append(
            SavingFinding(
                kind="subscriptions",
                amount_year=ml.q(sum((s.yearly for s in subs), Z)),
                values={
                    "count": str(len(subs)),
                    "items": [
                        {"name": s.name, "amount": f"{s.amount:.2f}", "yearly": f"{s.yearly:.2f}"} for s in subs[:5]
                    ],
                },
            )
        )

    # 3. Категория, которая выросла против среднего за три месяца.
    month = last_full_month(today)
    # Только то, на что человек влияет сам: рост закупок, налогов и зарплаты — это оборот дела, а не переплата.
    growth = [t for t in ml.trends(list(rows), month) if t.direction == "up" and t.usual > 0 and t.key in OWN_CHOICE]
    if growth:
        top = growth[0]
        findings.append(
            SavingFinding(
                kind="category_growth",
                amount_year=ml.q(top.diff * 12),
                values={
                    "category": top.key,
                    "month": ml.month_key(month),
                    "current": f"{top.current:.2f}",
                    "usual": f"{top.usual:.2f}",
                    "diff": f"{top.diff:.2f}",
                    "percent": str(top.diff_percent) if top.diff_percent is not None else "",
                },  # fmt: skip
            )
        )

    # 4. Похожие на двойные оплаты.
    dups = ml.possible_duplicates(period)
    if dups:
        findings.append(
            SavingFinding(
                kind="duplicates",
                amount_year=ml.q(sum((d.amount for d in dups), Z)),
                values={
                    "count": str(len(dups)),
                    "items": [
                        {
                            "name": d.name,
                            "amount": f"{d.amount:.2f}",
                            "first": d.first.isoformat(),
                            "second": d.second.isoformat(),
                        }
                        for d in dups[:5]
                    ],
                },  # fmt: skip
            )
        )

    # 5. Комиссии за снятие наличных.
    cash_fees = [
        t for t in year_rows if t.direction == "debit" and t.category == "bank_fee" and "наличн" in t.purpose.lower()
    ]
    if cash_fees:
        total = ml.q(sum((t.amount for t in cash_fees), Z))
        findings.append(
            SavingFinding(
                kind="cash_fees", amount_year=total, values={"count": str(len(cash_fees)), "total": f"{total:.2f}"}
            )
        )

    # 6. Свободный остаток: наименьший остаток за 90 дней и доход по депозиту этого банка на него.
    if deposit_rate is not None:
        flow = sum((t.amount if t.direction == "credit" else -t.amount for t in period), Z)
        opening = ml.q(
            balance_now
            - flow
            - sum((t.amount if t.direction == "credit" else -t.amount for t in rows if _day(t) > date_to), Z)
        )
        low = ml.min_balance(opening, period, date_from, date_to)
        if low >= max(deposit_min, D("100.00")):
            income = ml.deposit_income(low, deposit_rate, 365)
            findings.append(
                SavingFinding(
                    kind="idle_balance",
                    amount_year=income,
                    values={
                        "min_balance": f"{low:.2f}",
                        "rate": format(deposit_rate, "f"),
                        "deposit": deposit_title,
                        "days": str(SAVINGS_DAYS),
                    },
                    action="open_deposit",
                    action_ref=deposit_id,
                )
            )

    # 7. Упущенный возврат: лучшая карта каталога по покупкам за шесть месяцев.
    if products:
        report = cashback_report(rows, products, today, 6)
        best_offer = report.offers[0] if report.offers else None
        if best_offer is not None and best_offer.net_year > 0 and report.reliable:
            findings.append(
                SavingFinding(
                    kind="missed_cashback",
                    amount_year=ml.q(best_offer.net_year),
                    values={
                        "card": best_offer.product.title,
                        "net_month": f"{best_offer.net_month:.2f}",
                        "months": "6",
                    },
                    action="order_card",
                    action_ref=best_offer.product.id,
                )
            )
    findings.sort(key=lambda f: (-f.amount_year, f.kind))
    return SavingsReport(date_from=date_from, date_to=date_to, findings=findings[:6])

"""Операция 4: аналитика доходов и расходов (READ). Суммы по категориям считает код в Decimal из выписки банка;
категории размечает банк (`TRANSACTION_CATEGORIES`)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    Z,
    category_name,
    money,
    period_assumption,
    period_of,
    pick_account,
    set_view,
    wlabel,
    wt,
)
from apps.common.bank_wave2 import TRANSACTION_CATEGORIES
from apps.common.money import Currency, format_date, q
from apps.common.operations import RiskClass

Category = Literal[
    "rent", "supplier", "salary", "tax", "fszn", "bank_fee", "acquiring", "customer", "own_transfer",
    "personal_income", "fx", "deposit", "loan", "other",
]  # fmt: skip
assert set(Category.__args__) == set(TRANSACTION_CATEGORIES)  # type: ignore[attr-defined]
TOP = 5


class AnalyzeCashflowInput(OpInput):
    period: str | None = Field(default=None, description="Период словами человека: «за квартал», «в последнем месяце»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    category: Category | None = Field(default=None, description="Категория, если спросили про одну: rent — аренда")
    direction: Literal["expense", "income", "both"] = Field(
        default="expense", description="expense — сколько потратил (по умолчанию), income — сколько пришло, both — оба"
    )
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


async def analyze_cashflow(ctx: OpContext, args: AnalyzeCashflowInput) -> OpResult:
    """Ответ одним числом первой строкой, дальше — по категории на строку, без нулевых строк (разбор показа)."""
    result = OpResult(summary_key="answer")
    period = period_of(ctx, args.period, args.date_from, args.date_to)
    period_assumption(result, period)
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "analyze_cashflow")
    if isinstance(acc, OpResult):
        return acc
    step, a, b = ctx.step_id, period.date_from, period.date_to
    if args.category:
        rows, ev = await ctx.gw.tracked("list_transactions_by_category", acc.id, a, b, args.category)
    else:
        rows, ev = await ctx.gw.tracked("list_transactions", acc.id, a, b, limit=1000)
    debit: dict[str, Decimal] = defaultdict(lambda: Z)
    credit: dict[str, Decimal] = defaultdict(lambda: Z)
    for tr in rows:
        cat = tr.category or "other"
        if tr.direction == "debit":
            debit[cat] += tr.amount
        else:
            credit[cat] += tr.amount
    income, expense = q(sum(credit.values(), Z)), q(sum(debit.values(), Z))
    f_in = ctx.facts.money(wlabel("income_total"), income, step=step, event=ev, source="calc")
    f_out = ctx.facts.money(wlabel("expense_total"), expense, step=step, event=ev, source="calc")
    f_cnt = ctx.facts.count(wlabel("operations_count"), len(rows), step=step, event=ev)
    dates = {"date_from": format_date(a), "date_to": format_date(b)}
    if args.category:
        cat = args.category
        spent = q(debit.get(cat, Z))
        amount = spent if spent > 0 or args.direction == "expense" else q(credit.get(cat, Z))
        name = category_name(cat)
        f_cat = ctx.facts.money(wlabel("category_total", category=name), amount, step=step, event=ev,
                                source="calc")  # fmt: skip
        result.fact_ids += [f_cat.id, f_cnt.id]
        head_key = "steps.category_spent_total" if amount == spent else "steps.category_received_total"
        result.summary_lines.append(wt(head_key, category=name, amount=money(amount), **dates))
        set_view(ctx, result, f_cat.id, [], None, (a, b))
    else:
        side = credit if args.direction == "income" else debit
        total_fact = f_in if args.direction == "income" else f_out
        total = income if args.direction == "income" else expense
        head_key = "steps.received_total" if args.direction == "income" else "steps.spent_total"
        result.fact_ids += [total_fact.id, f_cnt.id]
        result.summary_lines.append(wt(head_key, amount=money(total), **dates))
        line_ids = []
        for cat, value in sorted(side.items(), key=lambda kv: kv[1], reverse=True)[:TOP]:
            if value <= 0:
                continue  # нулевые строки не показываем
            name = category_name(cat)
            f = ctx.facts.money(wlabel("category_total", category=name), q(value), step=step, event=ev, source="calc")
            line_ids.append(f.id)
            result.summary_lines.append(wt("steps.category_amount", category=_cap(name), amount=money(value)))
        if args.direction == "both":
            f_net = ctx.facts.money(wlabel("net_flow"), q(income - expense), step=step, event=ev, source="calc",
                                    derived_from=[f_in.id, f_out.id], formula=f"{f_in.id} − {f_out.id}")  # fmt: skip
            result.fact_ids += [f_in.id, f_net.id]
            result.summary_lines.append(wt("steps.received_total", amount=money(income), **dates))
        result.fact_ids += line_ids
        if not rows:
            result.summary_lines.append(wt("summary.nothing"))
        set_view(ctx, result, total_fact.id, line_ids, total_fact.id, (a, b))
        top = max(side.items(), key=lambda kv: kv[1], default=("other", Z))
        name, amount = category_name(top[0]), q(top[1])
    result.brief = texts.t("operations.analyze_cashflow.brief", category=name, amount=money(amount), **dates)
    result.data_for_model = {
        "date_from": a.isoformat(), "date_to": b.isoformat(), "income": f"{income:.2f}", "expense": f"{expense:.2f}",
        "by_category_debit": {k: f"{v:.2f}" for k, v in debit.items() if v > 0},
        "by_category_credit": {k: f"{v:.2f}" for k, v in credit.items() if v > 0},
    }  # fmt: skip
    return result


OPERATION = Operation(
    name="analyze_cashflow",
    catalog_no=4,
    risk=RiskClass.READ,
    input_model=AnalyzeCashflowInput,
    handler=analyze_cashflow,
    description_for_model=(
        "Доходы и расходы за период по категориям из выписки: аренда, поставщики, налоги, зарплата и т. д. "
        "Вызывай на «сколько ушло на аренду за квартал», «на что больше всего трачу». Суммы считает код."
    ),
    section="accounts",
    wave=2,
    example="Сколько ушло на аренду за квартал?",
)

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
    "personal_income", "fx", "deposit", "other",
]  # fmt: skip
assert set(Category.__args__) == set(TRANSACTION_CATEGORIES)  # type: ignore[attr-defined]
TOP = 5


class AnalyzeCashflowInput(OpInput):
    period: str | None = Field(default=None, description="Период словами человека: «за квартал», «в прошлом месяце»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    category: Category | None = Field(default=None, description="Категория, если спросили про одну: rent — аренда")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")


async def analyze_cashflow(ctx: OpContext, args: AnalyzeCashflowInput) -> OpResult:
    result = OpResult(summary_key="answer")
    period = period_of(ctx, args.period, args.date_from, args.date_to)
    period_assumption(result, period)
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "analyze_cashflow", result)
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
    result.fact_ids += [f_in.id, f_out.id, f_cnt.id]
    if args.category:
        cat = args.category
        amount = q(debit.get(cat, Z)) if debit.get(cat) else q(credit.get(cat, Z))
        f_cat = ctx.facts.money(wlabel("category_total", category=category_name(cat)), amount, step=step, event=ev,
                                source="calc")  # fmt: skip
        result.fact_ids.insert(0, f_cat.id)
        name = category_name(cat)
    else:
        net = q(income - expense)
        f_net = ctx.facts.money(wlabel("net_flow"), net, step=step, event=ev, source="calc",
                                derived_from=[f_in.id, f_out.id], formula=f"{f_in.id} − {f_out.id}")  # fmt: skip
        result.fact_ids.append(f_net.id)
        top = sorted(debit.items(), key=lambda kv: kv[1], reverse=True)[:TOP]
        for cat, value in top:
            f = ctx.facts.money(wlabel("category_total", category=category_name(cat)), q(value), step=step, event=ev,
                                source="calc")  # fmt: skip
            result.fact_ids.append(f.id)
            result.summary_lines.append(wt("steps.category_line", category=category_name(cat), debit=money(value),
                                           credit=money(credit.get(cat, Z))))  # fmt: skip
        name, amount = (category_name(top[0][0]), q(top[0][1])) if top else (category_name("other"), Z)
    if args.category:
        set_view(ctx, result, result.fact_ids[0], [f_out.id, f_in.id], None, (a, b))
    else:
        rows_ids = [i for i in result.fact_ids if i not in (f_in.id, f_out.id, f_cnt.id, f_net.id)]
        set_view(ctx, result, f_out.id, rows_ids, f_out.id, (a, b))
    result.brief = texts.t("operations.analyze_cashflow.brief", date_from=format_date(a), date_to=format_date(b),
                           category=name, amount=money(amount))  # fmt: skip
    result.summary_lines.insert(0, result.brief)
    result.data_for_model = {
        "date_from": a.isoformat(), "date_to": b.isoformat(), "income": f"{income:.2f}", "expense": f"{expense:.2f}",
        "by_category_debit": {k: f"{v:.2f}" for k, v in debit.items()},
        "by_category_credit": {k: f"{v:.2f}" for k, v in credit.items()},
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

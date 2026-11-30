"""Операция 4: аналитика доходов и расходов (READ). Суммы по категориям считает код в Decimal из выписки банка.

«Потрачено» и категории — те же, что на главной и в аналитике (`moneylogic.spending_category`): перевод себе на карту
и между своими счетами — движение денег, а не трата. Иначе ответ и экран показывают разные числа
(круг проверяющих 2: 9 734,74 в ответе и 6 784,74 на главной). Одна категория банка считается по его разметке."""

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
# как в отчёте банка о тратах: платёж по кредиту — трата, перевод себе — нет
NOT_SPENT = frozenset({"income", "transfer"})
# категория выписки → категория аналитики: у них один и тот же ответ (аренда, налоги, комиссии…)
SPEND_OF = {
    "rent": "rent", "supplier": "suppliers", "salary": "salary", "tax": "taxes", "fszn": "taxes", "bank_fee": "fees",
}  # fmt: skip


class AnalyzeCashflowInput(OpInput):
    period: str | None = Field(default=None, description="Период словами человека: «за квартал», «в последнем месяце»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    category: Category | None = Field(default=None, description="Категория, если спросили про одну: rent — аренда")
    direction: Literal["expense", "income", "both"] = Field(
        default="expense", description="expense — сколько потратил (по умолчанию), income — сколько пришло, both — оба"
    )
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")


def spend_name(key: str) -> str:
    """Название категории трат — то же, что в аналитике («Поставщики и товары»)."""
    return texts.t_or(f"money.categories.{key}", texts.t("money.categories.other"))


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
    spent: dict[str, Decimal] = defaultdict(lambda: Z)
    moved = {"debit": Z, "credit": Z}  # себе и между счетами: не трата и не доход
    for tr in rows:
        if tr.direction == "debit" and tr.spending not in NOT_SPENT:
            spent[tr.spending or "none"] += tr.amount
        elif tr.direction == "debit" or tr.spending == "transfer":
            moved[tr.direction] += tr.amount
    income, expense = q(sum(credit.values(), Z)), q(sum(debit.values(), Z))
    f_in = ctx.facts.money(wlabel("income_total"), income, step=step, event=ev, source="calc")
    f_out = ctx.facts.money(wlabel("expense_total"), expense, step=step, event=ev, source="calc")
    f_cnt = ctx.facts.count(wlabel("operations_count"), len(rows), step=step, event=ev)
    dates = {"date_from": format_date(a), "date_to": format_date(b)}
    if args.category:
        cat = args.category
        gone = q(debit.get(cat, Z))
        amount = gone if gone > 0 or args.direction == "expense" else q(credit.get(cat, Z))
        name = category_name(cat)
        f_cat = ctx.facts.money(wlabel("category_total", category=name), amount, step=step, event=ev,
                                source="calc")  # fmt: skip
        result.fact_ids += [f_cat.id, f_cnt.id]
        if amount == gone and (key := SPEND_OF.get(cat)) is not None:
            # тот же вид, что у «сколько ушло на рекламу»: фраза, карточка и ссылка на аналитику этой категории
            from apps.agent.tools.money.reads import one_category_view

            one_category_view(ctx, result, key, f_cat.id, amount, f_cnt.raw, (a, b))
        else:
            head_key = "steps.category_spent_total" if amount == gone else "steps.category_received_total"
            result.summary_lines.append(wt(head_key, category=name, amount=money(amount), **dates))
            set_view(ctx, result, f_cat.id, [], None, (a, b))
    else:
        incoming = args.direction == "income"
        name_of = category_name if incoming else spend_name
        away = q(moved["credit" if incoming else "debit"])
        side = {k: v for k, v in (credit if incoming else spent).items() if v > 0}  # нулевые строки не показываем
        if incoming and away:
            side = defaultdict(lambda: Z)
            for tr in rows:
                if tr.direction == "credit" and tr.spending != "transfer":
                    side[tr.category or "other"] += tr.amount
        total = q(sum(side.values(), Z))
        label = wlabel("received_total" if incoming else "spent_total")
        total_fact = ctx.facts.money(label, total, step=step, event=ev, source="calc")
        head_key = "steps.received_total" if incoming else "steps.spent_total"
        result.fact_ids += [total_fact.id, f_cnt.id]
        result.summary_lines.append(wt(head_key, amount=money(total), **dates))
        line_ids = []
        ranked = sorted(side.items(), key=lambda kv: kv[1], reverse=True)
        for cat, value in ranked[: TOP if len(ranked) > TOP + 1 else TOP + 1]:
            name = name_of(cat)
            f = ctx.facts.money(wlabel("category_total", category=name), q(value), step=step, event=ev, source="calc")
            line_ids.append(f.id)
            result.summary_lines.append(wt("steps.category_amount", category=_cap(name), amount=money(value)))
        rest = q(total - sum((v for _, v in ranked[: len(line_ids)]), Z))
        if rest > 0:
            # строк пять, а итог — по всем: остальное названо числом, чтобы строки сходились с итогом
            f = ctx.facts.money(wlabel("category_rest"), rest, step=step, event=ev, source="calc")
            line_ids.append(f.id)
            others = len(ranked) - len(line_ids) + 1
            result.summary_lines.append(wt("steps.category_rest", count=others, amount=money(rest)))
        if away > 0:
            f = ctx.facts.money(wlabel("moved_total"), away, step=step, event=ev, source="calc")
            result.fact_ids.append(f.id)
            result.summary_lines.append(wt("steps.moved_in" if incoming else "steps.moved_out", amount=money(away)))
        if args.direction == "both":
            f_net = ctx.facts.money(wlabel("net_flow"), q(income - expense), step=step, event=ev, source="calc",
                                    derived_from=[f_in.id, f_out.id], formula=f"{f_in.id} − {f_out.id}")  # fmt: skip
            came = q(income - moved["credit"])  # между своими счетами — не доход, как и не трата
            diff = q(came - total)
            f_came = ctx.facts.money(wlabel("received_total"), came, step=step, event=ev, source="calc")
            f_diff = ctx.facts.money(wlabel("flow_diff"), abs(diff), step=step, event=ev, source="calc",
                                     derived_from=[f_came.id, total_fact.id],
                                     formula=f"{f_came.id} − {total_fact.id}")  # fmt: skip
            result.fact_ids += [f_in.id, f_net.id, f_came.id, f_diff.id]
            key = "steps.flow_plus" if diff > 0 else "steps.flow_minus" if diff < 0 else "steps.flow_even"
            result.summary_lines[:] = [
                line for line in result.summary_lines if line != wt(head_key, amount=money(total), **dates)]
            shown = {"income": money(came), "spent": money(total), "diff": money(abs(diff))}
            result.summary_lines.insert(0, wt(key, **shown, **dates))
        result.fact_ids += line_ids
        if not rows:
            result.summary_lines.append(wt("summary.nothing"))
        set_view(ctx, result, total_fact.id, line_ids, total_fact.id, (a, b))
        top = max(side.items(), key=lambda kv: kv[1], default=("other", Z))
        name, amount = name_of(top[0]), q(top[1])
        if args.direction == "both":
            result.fact_ids.append(f_out.id)
    result.brief = texts.t("operations.analyze_cashflow.brief", category=name, amount=money(amount), **dates)
    result.data_for_model = {
        "date_from": a.isoformat(), "date_to": b.isoformat(), "income": f"{income:.2f}", "expense": f"{expense:.2f}",
        "spent": f"{q(sum(spent.values(), Z)):.2f}", "not_spending": f"{q(moved['debit']):.2f}",
        "by_category_spent": {spend_name(k): f"{v:.2f}" for k, v in spent.items() if v > 0},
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

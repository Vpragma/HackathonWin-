"""Операция 8: сверка расчётов с контрагентом (READ). Выставлено — по счетам банка, оплачено — по выписке; разницу
считает код в Decimal. Поставщик: входящие счета против наших списаний; покупатель: наши счета против поступлений."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    money,
    period_assumption,
    period_of,
    pick_account,
    resolve_counterparty,
    set_view,
    sum_money,
    wlabel,
    wt,
)
from apps.common.money import Currency, format_date, q
from apps.common.operations import RiskClass


class ReconcileInput(OpInput):
    counterparty_id: str | None = Field(default=None, description="Контрагент cp_… или его название/метка")
    period: str | None = Field(default=None, description="Период словами: «за год», «за квартал»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")


async def reconcile_counterparty(ctx: OpContext, args: ReconcileInput) -> OpResult:
    result = OpResult(summary_key="answer")
    cp = await resolve_counterparty(ctx, args.counterparty_id, "reconcile_counterparty")
    if isinstance(cp, OpResult):
        return cp
    period = period_of(ctx, args.period or wt("phrases.this_year"), args.date_from, args.date_to)
    period_assumption(result, period)
    acc = await pick_account(ctx, None, Currency.BYN, "reconcile_counterparty", result)
    if isinstance(acc, OpResult):
        return acc
    a, b, step = period.date_from, period.date_to, ctx.step_id
    incoming, ev_in = await ctx.gw.tracked("list_invoices", "incoming", counterparty_id=cp.id)
    outgoing, ev_out = await ctx.gw.tracked("list_invoices", "outgoing", counterparty_id=cp.id)
    rows, ev_tx = await ctx.gw.tracked("list_transactions", acc.id, a, b, counterparty_id=cp.id, limit=1000)
    in_period = [i for i in incoming if a <= i.issued_at <= b and i.status != "cancelled"]
    out_period = [i for i in outgoing if a <= i.issued_at <= b and i.status != "cancelled"]
    paid = sum_money(t.amount for t in rows if t.direction == "debit")
    received = sum_money(t.amount for t in rows if t.direction == "credit")
    as_supplier = bool(in_period) or paid > 0 or not (out_period or received > 0)
    if as_supplier:
        invoiced, settled, ev_inv = sum_money(i.amount for i in in_period), paid, ev_in
    else:
        invoiced, settled, ev_inv = sum_money(i.amount for i in out_period), received, ev_out
    diff = q(invoiced - settled)
    f_inv = ctx.facts.money(wlabel("invoiced"), invoiced, step=step, event=ev_inv, source="calc")
    f_paid = ctx.facts.money(wlabel("paid"), settled, step=step, event=ev_tx, source="calc")
    f_diff = ctx.facts.money(wlabel("difference"), diff, step=step, event=None, source="calc",
                             derived_from=[f_inv.id, f_paid.id], formula=f"{f_inv.id} − {f_paid.id}")  # fmt: skip
    f_cp = ctx.facts.text(texts.label("counterparty"), cp.name, step=step, event=ev_in)
    result.fact_ids += [f_cp.id, f_inv.id, f_paid.id, f_diff.id]
    set_view(ctx, result, f_diff.id, [f_inv.id, f_paid.id], f_diff.id, (a, b))
    result.brief = texts.t("operations.reconcile_counterparty.brief", counterparty=cp.name, date_from=format_date(a),
                           date_to=format_date(b), invoiced=money(invoiced), paid=money(settled),
                           difference=money(diff))  # fmt: skip
    result.summary_lines.insert(0, result.brief)
    result.data_for_model = {"counterparty_id": cp.id, "role": "supplier" if as_supplier else "customer",
                             "invoiced": f"{invoiced:.2f}", "paid": f"{settled:.2f}", "difference": f"{diff:.2f}",
                             "invoices": len(in_period if as_supplier else out_period)}  # fmt: skip
    return result


OPERATION = Operation(
    name="reconcile_counterparty",
    catalog_no=8,
    risk=RiskClass.READ,
    input_model=ReconcileInput,
    handler=reconcile_counterparty,
    description_for_model=(
        "Сверка расчётов с контрагентом за период: сколько выставлено счетов, сколько оплачено, какая разница. "
        "Вызывай на «сверь расчёты с Белмебельторгом за год», «кто кому сколько должен с …». Считает код."
    ),
    section="counterparties",
    wave=2,
    example="Сверь расчёты с Белмебельторгом за год",
)

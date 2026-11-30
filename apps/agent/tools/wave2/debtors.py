"""Операция 22: кто мне должен (READ). Неоплаченные выставленные счета из банка; итоги считает код в Decimal."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult, Shown
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import money, period_assumption, period_of, set_view, sum_money, wlabel, wt
from apps.common.agent_response import Assumption
from apps.common.money import format_date
from apps.common.operations import RiskClass

MAX_LINES = 10


class ListDebtorsInput(OpInput):
    period: str | None = Field(default=None, description="За какой период выставлены счета: «за ноябрь»; можно пусто")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    overdue_only: bool = Field(default=False, description="Только просроченные")


async def list_debtors(ctx: OpContext, args: ListDebtorsInput) -> OpResult:
    result = OpResult(summary_key="answer")
    invoices, ev = await ctx.gw.tracked("list_invoices", "outgoing", status="unpaid")
    if args.period or args.date_from or args.date_to:
        period = period_of(ctx, args.period, args.date_from, args.date_to)
        period_assumption(result, period)
        mine = [i for i in invoices if period.date_from <= i.issued_at <= period.date_to]
        if mine or not invoices:
            invoices = mine
        else:
            result.assumptions[:] = [Assumption(kind="period", text=wt(
                "assumptions_extra.debtors_all", date_from=format_date(period.date_from),
                date_to=format_date(period.date_to)))]  # fmt: skip
    if args.overdue_only:
        invoices = [i for i in invoices if i.status == "overdue" or i.due_date < ctx.today]
    invoices.sort(key=lambda i: (i.due_date, i.id))
    step = ctx.step_id
    total = sum_money(i.amount - i.paid_amount for i in invoices)
    overdue = sum_money(i.amount - i.paid_amount for i in invoices if i.status == "overdue" or i.due_date < ctx.today)
    f_cnt = ctx.facts.count(wlabel("debtors_count"), len(invoices), step=step, event=ev)
    f_tot = ctx.facts.money(wlabel("debtors_total"), total, step=step, event=ev, source="calc")
    f_ovd = ctx.facts.money(wlabel("overdue_total"), overdue, step=step, event=ev, source="calc")
    result.fact_ids += [f_cnt.id, f_tot.id, f_ovd.id]
    names: dict[str, str] = {}
    for inv in invoices[:MAX_LINES]:
        if inv.counterparty_id not in names:
            cp = await ctx.gw.get_counterparty(inv.counterparty_id)
            names[inv.counterparty_id] = cp.name
        rest = inv.amount - inv.paid_amount
        f = ctx.facts.money(wlabel("debt_line", counterparty=names[inv.counterparty_id], invoice_number=inv.number),
                            rest, inv.currency, step=step, event=ev)  # fmt: skip
        result.fact_ids.append(f.id)
        result.shown.append(Shown("debtor", id=inv.id, title=names[inv.counterparty_id], amount=rest,
                                  counterparty_id=inv.counterparty_id,
                                  counterparty_name=names[inv.counterparty_id]))  # fmt: skip
        mark = wt("steps.overdue_mark") if inv.status == "overdue" or inv.due_date < ctx.today else ""
        result.summary_lines.append(wt("steps.debtor_line", counterparty=names[inv.counterparty_id],
                                       amount=money(rest, inv.currency), invoice_number=inv.number,
                                       due_date=format_date(inv.due_date), overdue=mark))  # fmt: skip
    lines = [i for i in result.fact_ids if i not in (f_cnt.id, f_tot.id, f_ovd.id)]
    set_view(ctx, result, f_tot.id, lines, f_tot.id)
    result.brief = texts.t("operations.list_debtors.brief", count=len(invoices), amount=money(total),
                           overdue_amount=money(overdue))  # fmt: skip
    result.summary_lines.insert(0, result.brief)
    result.data_for_model = {"count": len(invoices), "total": f"{total:.2f}", "overdue": f"{overdue:.2f}",
                             "invoices": [{"invoice_id": i.id, "counterparty_id": i.counterparty_id,
                                           "amount": f"{i.amount - i.paid_amount:.2f}", "due_date":
                                           i.due_date.isoformat(), "status": i.status} for i in invoices]}  # fmt: skip
    return result


OPERATION = Operation(
    name="list_debtors",
    catalog_no=22,
    risk=RiskClass.READ,
    input_model=ListDebtorsInput,
    handler=list_debtors,
    description_for_model=(
        "Кто должен клиенту: неоплаченные выставленные им счета, сколько всего и сколько просрочено. "
        "Вызывай на «кто мне должен», «кто не оплатил счета за ноябрь»."
    ),
    section="invoices",
    wave=2,
    example="Кто мне должен?",
)

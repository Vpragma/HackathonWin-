"""Операция 26: поступления по эквайрингу (READ). Продажи, комиссию и зачисление по терминалам считает банк."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import money, period_assumption, period_of, set_view, wlabel, wt
from apps.common.money import format_date
from apps.common.operations import RiskClass


class AcquiringInput(OpInput):
    period: str | None = Field(default=None, description="Период словами: «за неделю», «вчера», «за ноябрь»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")


async def get_acquiring_income(ctx: OpContext, args: AcquiringInput) -> OpResult:
    result = OpResult(summary_key="answer")
    period = period_of(ctx, args.period or wt("phrases.week"), args.date_from, args.date_to, default_days=7)
    period_assumption(result, period)
    s, ev = await ctx.gw.tracked("get_acquiring_summary", period.date_from, period.date_to)
    step = ctx.step_id
    facts = [
        ctx.facts.money(wlabel("acquiring_total"), s.total, step=step, event=ev),
        ctx.facts.money(wlabel("acquiring_fee"), s.fee_total, step=step, event=ev),
        ctx.facts.money(wlabel("acquiring_net"), s.net_total, step=step, event=ev),
        ctx.facts.count(wlabel("acquiring_count"), s.count, step=step, event=ev),
    ]
    result.fact_ids += [f.id for f in facts]
    set_view(ctx, result, facts[0].id, [facts[0].id, facts[1].id, facts[2].id, facts[3].id], facts[2].id,
             (period.date_from, period.date_to))  # fmt: skip
    for t in s.terminals:
        result.summary_lines.append(wt("steps.acquiring_line", terminal=t.title, total=money(t.total),
                                       fee=money(t.fee), count=t.count))  # fmt: skip
    if s.count == 0:
        result.summary_lines.append(wt("summary.nothing"))
    result.brief = texts.t("operations.get_acquiring_income.brief", date_from=format_date(period.date_from),
                           date_to=format_date(period.date_to), amount=money(s.total),
                           fee=money(s.fee_total))  # fmt: skip
    result.summary_lines.insert(0, result.brief)
    result.data_for_model = {"total": f"{s.total:.2f}", "fee": f"{s.fee_total:.2f}", "net": f"{s.net_total:.2f}",
                             "count": s.count, "terminals": len(s.terminals)}  # fmt: skip
    return result


OPERATION = Operation(
    name="get_acquiring_income",
    catalog_no=26,
    risk=RiskClass.READ,
    input_model=AcquiringInput,
    handler=get_acquiring_income,
    description_for_model=(
        "Поступления по эквайрингу (оплаты картами через терминалы) за период: продажи, комиссия банка, "
        "сколько зачислено. Вызывай на «сколько пришло по терминалу за неделю»."
    ),
    section="products",
    wave=2,
    example="Сколько пришло по терминалу за неделю?",
)

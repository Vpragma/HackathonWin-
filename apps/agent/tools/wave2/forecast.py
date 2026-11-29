"""Операция 3: прогноз остатка (READ). Считает код в Decimal из данных банка: доступно сейчас + ожидаемые
поступления по выставленным счетам − обязательные платежи по календарю − входящие счета к оплате − платежи
по расписанию. Модель ничего не считает (Р-40)."""

from __future__ import annotations

from datetime import date, timedelta

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import Z, money, pick_account, set_view, sum_money, target_date, wlabel, wt
from apps.common.agent_response import Assumption
from apps.common.money import Currency, format_date, q
from apps.common.operations import RiskClass

FORECAST_MAX_DAYS = 366  # дальше года прогноз не считаем


class ForecastBalanceInput(OpInput):
    until: date | None = Field(default=None, description="На какую дату прогноз, если названа точно")
    period: str | None = Field(default=None, description="Словами человека: «до конца месяца», «до пятницы»")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")


def _schedule_dates(next_date: date | None, kind: str, until: date) -> list[date]:
    out: list[date] = []
    when = next_date
    while when is not None and when <= until and len(out) < 12:
        out.append(when)
        if kind != "monthly":
            break
        month = when.month % 12 + 1
        year = when.year + (when.month == 12)
        when = date(year, month, min(when.day, 28))
    return out


async def forecast_balance(ctx: OpContext, args: ForecastBalanceInput) -> OpResult:
    result = OpResult(summary_key="answer")
    until = target_date(args.period, args.until, ctx.today)
    horizon = ctx.today + timedelta(days=FORECAST_MAX_DAYS)
    if until > horizon:
        # дальше года прогноз по двум неделям эквайринга — выдумка: считаем на год и говорим об этом прямо
        until = horizon
        result.assumptions.append(
            Assumption(kind="period", text=wt("assumptions_extra.forecast_cap", date=format_date(horizon)))
        )
    if until < ctx.today:
        until = ctx.today
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "forecast_balance")
    if isinstance(acc, OpResult):
        return acc
    step = ctx.step_id
    bal, ev_bal = await ctx.gw.tracked("get_balance", acc.id)
    outgoing, ev_out = await ctx.gw.tracked("list_invoices", "outgoing", status="unpaid")
    incoming, ev_in = await ctx.gw.tracked("list_invoices", "incoming", status="unpaid")
    obligations, ev_obl = await ctx.gw.tracked("list_obligations", ctx.today, until)
    schedules, ev_sch = await ctx.gw.tracked("list_schedules", status="active")

    income = sum_money(i.amount - i.paid_amount for i in outgoing if ctx.today <= i.due_date <= until)
    to_pay = sum_money(i.amount - i.paid_amount for i in incoming if i.due_date <= until)
    duties = sum_money(o.amount for o in obligations if o.status != "paid" and o.due_date <= until)
    planned = sum_money(s.amount for s in schedules if s.from_account_id == acc.id
                        for _ in _schedule_dates(s.next_date, s.rule.kind, until))  # fmt: skip
    window = 14
    acq, ev_acq = await ctx.gw.tracked("get_acquiring_summary", ctx.today - timedelta(days=window), ctx.today)
    per_day = q(acq.net_total / window)
    days_ahead = max((until - ctx.today).days, 0)
    acquiring = q(per_day * days_ahead)
    forecast = bal.available + income + acquiring - duties - to_pay - planned

    f_av = ctx.facts.money(texts.label("available_on", account=acc.title), bal.available, step=step, event=ev_bal)
    f_inc = ctx.facts.money(wlabel("expected_income"), income, step=step, event=ev_out)
    f_obl = ctx.facts.money(wlabel("expected_obligations"), duties, step=step, event=ev_obl)
    f_inv = ctx.facts.money(wlabel("expected_invoices"), to_pay, step=step, event=ev_in)
    f_sch = ctx.facts.money(wlabel("expected_schedules"), planned, step=step, event=ev_sch)
    f_date = ctx.facts.date(wlabel("forecast_date"), until, step=step, event=None, source="calc")
    f_per = ctx.facts.money(wlabel("acquiring_per_day"), per_day, step=step, event=ev_acq, source="calc")
    f_acq = ctx.facts.money(wlabel("expected_acquiring"), acquiring, step=step, event=ev_acq, source="calc",
                            derived_from=[f_per.id], formula=f"{f_per.id} × {days_ahead}")  # fmt: skip
    f_res = ctx.facts.money(wlabel("forecast_balance"), forecast, step=step, event=None, source="calc",
                            derived_from=[f_av.id, f_inc.id, f_acq.id, f_obl.id, f_inv.id, f_sch.id],
                            formula=(f"{f_av.id} + {f_inc.id} + {f_acq.id} − {f_obl.id} − {f_inv.id} "
                                     f"− {f_sch.id}"))  # fmt: skip
    result.fact_ids += [f_res.id, f_date.id, f_av.id, f_inc.id, f_acq.id, f_obl.id, f_inv.id, f_sch.id, f_per.id]
    set_view(ctx, result, f_res.id, [f_av.id, f_inc.id, f_acq.id, f_obl.id, f_inv.id, f_sch.id], f_res.id,
             (ctx.today, until))  # fmt: skip
    phrase = args.period or (format_date(args.until) if args.until else wt("phrases.until_month_end"))
    period_text = texts.t("assumptions.period", phrase=phrase, date_from=format_date(ctx.today),
                          date_to=format_date(until))  # fmt: skip
    result.assumptions.append(Assumption(kind="period", text=period_text))
    result.summary_lines.append(wt("steps.forecast", available=money(bal.available), date=format_date(until),
                                   income=money(income + acquiring), obligations=money(duties),
                                   invoices=money(to_pay), schedules=money(planned)))  # fmt: skip
    result.summary_lines.append(wt("steps.forecast_acquiring", days=window, per_day=money(per_day)))
    if forecast < Z:
        short = money(-forecast)
        result.summary_lines.append(wt("steps.forecast_negative", date=format_date(until), shortfall=short))
    result.brief = texts.t("operations.forecast_balance.brief", date=format_date(until), amount=money(forecast))
    result.summary_lines.insert(0, result.brief)
    result.data_for_model = {"date": until.isoformat(), "forecast": f"{forecast:.2f}",
                             "available": f"{bal.available:.2f}", "expected_income": f"{income:.2f}",
                             "obligations": f"{duties:.2f}", "invoices_to_pay": f"{to_pay:.2f}",
                             "scheduled": f"{planned:.2f}"}  # fmt: skip
    return result


OPERATION = Operation(
    name="forecast_balance",
    catalog_no=3,
    risk=RiskClass.READ,
    input_model=ForecastBalanceInput,
    handler=forecast_balance,
    description_for_model=(
        "Прогноз остатка на дату: сколько останется после ожидаемых поступлений по выставленным счетам, "
        "обязательных платежей, входящих счетов и платежей по расписанию. Считает код по данным банка. "
        "Вызывай на «хватит ли денег до конца месяца», «сколько останется к пятнице»."
    ),
    section="accounts",
    wave=2,
    example="Хватит ли денег до конца месяца?",
)

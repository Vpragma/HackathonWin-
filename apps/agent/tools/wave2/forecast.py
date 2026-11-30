"""Операция 3: прогноз остатка (READ). Считает код в Decimal из данных банка: доступно сейчас + ожидаемые
поступления по выставленным счетам − обязательные платежи по календарю − входящие счета к оплате − платежи
по расписанию. Модель ничего не считает (Р-40)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    NEW_YEAR_RE,
    Z,
    money,
    named_target,
    pick_account,
    set_view,
    sum_money,
    target_date,
    wlabel,
    wt,
)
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


SPEND_RE = re.compile(
    r"(?:сколько|скока|кольки)\s+(?:\S+\s+){0,4}?(?:потрачу|истрачу|уйдет|уходит|потратится|придется|спишут|выйдет|патрачу|пойдзе)"
)
ENOUGH_RE = re.compile(r"(?<![а-я])(?:хватит|хватает|хопиць|дотяну|протяну|уложусь|не\s+уйду|дотянуть|достаточно)")
HABIT = frozenset({"other", "rent", "bank_fee"})  # налоги, зарплата и поставщики — из календаря и счетов


async def _habit(ctx: OpContext, account_id: str, planned: set, days: int) -> tuple[Decimal, str | None]:
    """Привычные траты на `days` дней вперёд: среднее за три полных месяца по покупкам, аренде и комиссиям. Что стоит на
    автоплатеже, уже учтено расписанием."""
    month = ctx.today.replace(day=1)
    start = month
    for _ in range(3):
        start = (start - timedelta(days=1)).replace(day=1)
    last = month - timedelta(days=1)
    rows, ev = await ctx.gw.tracked("list_transactions", account_id, start, last, direction="debit", limit=1000)
    total = sum_money(t.amount for t in rows if (t.category or "other") in HABIT and t.counterparty_id not in planned)
    return q(total * days / max((month - start).days, 1)), ev


@dataclass(frozen=True)
class Outlook:
    """Что придёт и что уйдёт со счёта до даты: одни и те же числа у прогноза и у «хватает ли на платёж по кредиту»."""

    available: Decimal
    income: Decimal
    acquiring: Decimal
    per_day: Decimal
    duties: Decimal
    to_pay: Decimal
    planned: Decimal
    habit: Decimal
    events: dict[str, str | None]

    @property
    def outgo(self) -> Decimal:
        return q(self.duties + self.to_pay + self.planned + self.habit)

    @property
    def balance(self) -> Decimal:
        return q(self.available + self.income + self.acquiring - self.outgo)


WINDOW = 14  # по скольким дням эквайринга считаем поступления


async def outlook(ctx: OpContext, account_id: str, until: date, *, spend: bool = False) -> Outlook:
    """`spend` — спросили о тратах; привычные траты учитываются и на срок от двадцати дней."""
    bal, ev_bal = await ctx.gw.tracked("get_balance", account_id)
    outgoing, ev_out = await ctx.gw.tracked("list_invoices", "outgoing", status="unpaid")
    incoming, ev_in = await ctx.gw.tracked("list_invoices", "incoming", status="unpaid")
    obligations, ev_obl = await ctx.gw.tracked("list_obligations", ctx.today, until)
    schedules, ev_sch = await ctx.gw.tracked("list_schedules", status="active")
    acq, ev_acq = await ctx.gw.tracked("get_acquiring_summary", ctx.today - timedelta(days=WINDOW), ctx.today)
    per_day = q(acq.net_total / WINDOW)
    days = max((until - ctx.today).days, 0)
    habit, ev_hab = Z, None
    if spend or days >= 20:
        habit, ev_hab = await _habit(ctx, account_id, {s.counterparty_id for s in schedules}, days)
    return Outlook(
        available=bal.available,
        income=sum_money(i.amount - i.paid_amount for i in outgoing if ctx.today <= i.due_date <= until),
        acquiring=q(per_day * days),
        per_day=per_day,
        duties=sum_money(o.amount for o in obligations if o.status != "paid" and o.due_date <= until),
        to_pay=sum_money(i.amount - i.paid_amount for i in incoming if i.due_date <= until),
        planned=sum_money(s.amount for s in schedules if s.from_account_id == account_id
                          for _ in _schedule_dates(s.next_date, s.rule.kind, until)),
        habit=habit,
        events={"bal": ev_bal, "out": ev_out, "in": ev_in, "obl": ev_obl, "sch": ev_sch, "acq": ev_acq, "hab": ev_hab},
    )  # fmt: skip


async def forecast_balance(ctx: OpContext, args: ForecastBalanceInput) -> OpResult:
    result = OpResult(summary_key="answer")
    said = (ctx.session.message or "").lower().replace("ё", "е").replace("і", "и")
    own = named_target(ctx.session.message, ctx.today)
    until = own or target_date(args.period, args.until, ctx.today)  # «до Нового года» — словами человека, а не модели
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
    # «сколько я потрачу», «хватит ли до Нового года» — привычные траты тоже в счёт: в среднем за три полных месяца
    look = await outlook(ctx, acc.id, until, spend=bool(SPEND_RE.search(said)))
    income, acquiring, per_day, window = look.income, look.acquiring, look.per_day, WINDOW
    duties, to_pay, planned = look.duties, look.to_pay, look.planned
    ev_bal, ev_out, ev_in = look.events["bal"], look.events["out"], look.events["in"]
    ev_obl, ev_sch, ev_acq = look.events["obl"], look.events["sch"], look.events["acq"]
    days_ahead = max((until - ctx.today).days, 0)
    forecast, habit, ev_hab = look.balance, look.habit, look.events["hab"]

    f_av = ctx.facts.money(texts.label("available_on", account=acc.title), look.available, step=step, event=ev_bal)
    f_inc = ctx.facts.money(wlabel("expected_income"), income, step=step, event=ev_out)
    f_obl = ctx.facts.money(wlabel("expected_obligations"), duties, step=step, event=ev_obl)
    f_inv = ctx.facts.money(wlabel("expected_invoices"), to_pay, step=step, event=ev_in)
    f_sch = ctx.facts.money(wlabel("expected_schedules"), planned, step=step, event=ev_sch)
    f_date = ctx.facts.date(wlabel("forecast_date"), until, step=step, event=None, source="calc")
    f_per = ctx.facts.money(wlabel("acquiring_per_day"), per_day, step=step, event=ev_acq, source="calc")
    f_acq = ctx.facts.money(wlabel("expected_acquiring"), acquiring, step=step, event=ev_acq, source="calc",
                            derived_from=[f_per.id], formula=f"{f_per.id} × {days_ahead}")  # fmt: skip
    parts = [f_av.id, f_inc.id, f_acq.id, f_obl.id, f_inv.id, f_sch.id]
    formula = f"{f_av.id} + {f_inc.id} + {f_acq.id} − {f_obl.id} − {f_inv.id} − {f_sch.id}"
    if habit:
        f_hab = ctx.facts.money(wlabel("expected_habit"), habit, step=step, event=ev_hab, source="calc")
        parts, formula = [*parts, f_hab.id], f"{formula} − {f_hab.id}"
    f_res = ctx.facts.money(wlabel("forecast_balance"), forecast, step=step, event=None, source="calc",
                            derived_from=parts, formula=formula)  # fmt: skip
    result.fact_ids += [f_res.id, f_date.id, f_av.id, f_inc.id, f_acq.id, f_obl.id, f_inv.id, f_sch.id, f_per.id]
    set_view(ctx, result, f_res.id, parts, f_res.id, (ctx.today, until))
    phrase = args.period or (format_date(args.until) if args.until else wt("phrases.until_month_end"))
    if own and NEW_YEAR_RE.search(said):
        phrase = wt("phrases.until_new_year")
    period_text = texts.t("assumptions.period", phrase=phrase, date_from=format_date(ctx.today),
                          date_to=format_date(until))  # fmt: skip
    result.assumptions.append(Assumption(kind="period", text=period_text))
    result.summary_lines.append(wt("steps.forecast", available=money(look.available), date=format_date(until),
                                   income=money(income + acquiring), obligations=money(duties),
                                   invoices=money(to_pay), schedules=money(planned)))  # fmt: skip
    if habit:
        # без этой строки показанные слагаемые с итогом не сходились (круг 3, С1)
        result.fact_ids.append(f_hab.id)
        result.summary_lines.append(wt("steps.forecast_habit", habit=money(habit)))
    result.summary_lines.append(wt("steps.forecast_acquiring", days=window, per_day=money(per_day)))
    if forecast < Z:
        short = money(-forecast)
        result.summary_lines.append(wt("steps.forecast_negative", date=format_date(until), shortfall=short))
    result.brief = texts.t("operations.forecast_balance.brief", date=format_date(until), amount=money(forecast))
    result.summary_lines.insert(0, result.brief)
    if SPEND_RE.search(said):
        spend = q(duties + to_pay + planned + habit)
        ctx.facts.money(wlabel("expected_spend"), spend, step=step, event=None, source="calc")
        result.summary_lines.insert(1, wt("steps.forecast_spend", date=format_date(until), total=money(spend),
                                          obligations=money(duties), invoices=money(to_pay), schedules=money(planned),
                                          habit=money(habit)))  # fmt: skip
    if ENOUGH_RE.search(said):
        # первая строка — ответ на вопрос «хватит ли»
        if forecast >= Z:
            result.summary_lines[0] = wt("steps.forecast_ok", date=format_date(until), amount=money(forecast))
        else:
            short = money(-forecast)
            result.summary_lines[0] = wt("steps.forecast_short", date=format_date(until), shortfall=short)
        result.brief = result.summary_lines[0]
    result.data_for_model = {"date": until.isoformat(), "forecast": f"{forecast:.2f}",
                             "available": f"{look.available:.2f}", "expected_income": f"{income:.2f}",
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

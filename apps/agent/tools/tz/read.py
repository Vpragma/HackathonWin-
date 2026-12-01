"""Чтения банка из ТЗ: остатки, платежи контрагенту, прогноз «хватит ли денег». Числа — из ответов банка, арифметика —
в Decimal; у каждого итога есть формула, у каждого пробела в данных — строка «этого в данных банка нет»."""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import Period, resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import (
    HISTORY_FROM,
    T,
    Z,
    all_payments,
    assume,
    call_option,
    choose,
    gap,
    payee_book,
    payment_line,
    payments_to,
    purses,
    resolve_payee,
    shown_of,
    tail,
)
from apps.common.agent_response import ResponseView
from apps.common.money import format_date, format_money, parse_amount, q
from apps.common.operations import RiskClass

MAX_ROWS = 8


# --- остатки ---------------------------------------------------------------------------------------------------------
class MoneyInput(OpInput):
    pass


async def tz_money(ctx: OpContext, args: MoneyInput) -> OpResult:  # noqa: ARG001
    found = await purses(ctx)
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    if not found:
        result.summary_lines = [T("money.no_accounts")]
        result.brief = T("money.no_accounts")
        gap(result, "no_accounts")
        return result
    lines: list[str] = []
    parts: list[str] = []
    total = Z
    asked = 0
    for p in (x for x in found if x.listed):
        asked += 1
        if p.balance is None:
            lines.append(T("money.no_balance", acc=p.name))
            gap(result, "no_balance", acc=p.name)
            continue
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        result.fact_ids.append(fact.id)
        parts.append(fact.id)
        total += p.balance
        lines.append(T("money.account", acc=p.name, amount=format_money(p.balance, p.acc.currency)))
    if len(parts) > 1:
        fact = ctx.facts.money(T("label.total"), total, step=step, event=None, source="calc", derived_from=parts,
                               formula=" + ".join(parts))  # fmt: skip
        result.fact_ids.append(fact.id)
        lines.append(T("money.total", amount=format_money(total)))
        result.view = ResponseView(table_fact_ids=parts, total_fact_id=fact.id)
    for p in (x for x in found if not x.listed):
        if p.balance is None:
            continue
        asked += 1
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        result.fact_ids.append(fact.id)
        lines.append(T("money.foreign", acc=p.name, amount=format_money(p.balance, p.acc.currency)))
        gap(result, "foreign_account", acc=p.name)
    count = ctx.facts.count(T("label.balance_requests"), asked, step=step, event=None, source="calc")
    lines.append(T("money.source", count=count.value))
    result.summary_lines = lines
    result.keep_lines = len(lines)
    result.brief = T("money.brief", count=len(found))
    result.data_for_model = {"total": f"{total:.2f}", "accounts": len(found)}
    return result


MONEY = Operation(
    name="tz_money",
    catalog_no=53,
    risk=RiskClass.READ,
    input_model=MoneyInput,
    handler=tz_money,
    description_for_model="Остатки по каждому счёту клиента и общий итог. Вызывай, когда спрашивают, сколько денег.",
    section="accounts",
    example="Сколько у меня денег?",
)


# --- платежи контрагенту ---------------------------------------------------------------------------------------------
class PaymentsInput(OpInput):
    counterparty_id: str | None = Field(default=None, max_length=64, description="Контрагент из справочника банка")
    query: str | None = Field(default=None, max_length=80, description="Как человек назвал контрагента")
    mode: Literal["latest", "list", "total", "favorites"] = Field(
        default="list", description="Последний, все, сумма или избранные документы (шаблоны)"
    )
    period: str | None = Field(default=None, max_length=60, description="Период словами: «в ноябре»")
    everyone: bool = Field(default=False, description="Все платежи клиента, а не одному контрагенту")


def _period(ctx: OpContext, words: str | None) -> Period:
    if not words:
        return Period(HISTORY_FROM, ctx.today, "", False)
    return resolve_period(words, ctx.today)


async def _everyone(ctx: OpContext, args: PaymentsInput) -> OpResult:
    """«Покажи мои платежи»: все исполненные платежи клиента. Истории нет — так и сказано, остаток показан."""
    period = _period(ctx, args.period)
    rows = await all_payments(ctx, period.date_from, period.date_to)
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    if not rows:
        lines = [T("payments.history_empty")]
        for p in (x for x in await purses(ctx) if x.listed and x.balance is not None):
            fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance or Z, step=step, event=p.event)
            result.fact_ids.append(fact.id)
            lines.append(T("money.account", acc=p.name, amount=format_money(p.balance or Z)))
        result.summary_lines = [*lines, T("payments.source")]
        result.brief = lines[0]
        gap(result, "no_income")
        return result
    ids: list[str] = []
    total = Z
    for t, _acc, ev in rows:
        fact = ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())),
                               t.amount, t.currency, step=step, event=ev)  # fmt: skip
        ids.append(fact.id)
        total += t.amount
    sum_fact = ctx.facts.money(T("label.planned"), total, step=step, event=None, source="calc", derived_from=ids,
                               formula=" + ".join(ids))  # fmt: skip
    count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=rows[0][2])
    result.fact_ids += [*ids, sum_fact.id, count.id]
    head = T("payments.everyone", count=count.value, amount=format_money(total))
    body = [T("payments.row_named", number=t.document_id or "", date=format_date(t.booked_at.date()),
              amount=format_money(t.amount, t.currency), counterparty=t.counterparty_name) for t, _a, _e in rows[:MAX_ROWS]]  # fmt: skip
    more = [T("payments.more", count=str(len(rows) - MAX_ROWS))] if len(rows) > MAX_ROWS else []
    result.summary_lines = [head, *body, *more, T("payments.source")]
    result.keep_lines = len(result.summary_lines)
    result.shown = [shown_of(t) for t, _a, _e in rows[:MAX_ROWS]]
    result.brief = head
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=sum_fact.id)
    gap(result, "no_income")
    return result


async def _favorites(ctx: OpContext) -> OpResult:
    """Избранные документы — шаблоны этого банка: повторить любой можно кнопкой или словами «заплати по шаблону …»."""
    docs, ev = await ctx.gw.tracked("list_documents", limit=500)
    marked = [d for d in docs if d.details.get("favorite") and d.payee is not None and d.amount is not None]
    if not marked:
        line = T("fav.none")
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    lines = [T("fav.head", count=str(len(marked)))]
    options = []
    for i, d in enumerate(marked[:MAX_ROWS], start=1):
        fact = ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount,
                               d.currency, step=ctx.step_id, event=ev)  # fmt: skip
        lines.append(T("payments.row_named", number=d.number, date=format_date(d.created_at.date()),
                       amount=fact.value + " " + (fact.unit or ""), counterparty=d.payee.name))  # fmt: skip
        options.append(call_option(i, T("fav.repeat", number=d.number, counterparty=d.payee.name), "tz_payment",
                                   document_id=d.id))  # fmt: skip
    asked = choose(PAYMENTS.name, "fav_pick", options)
    asked.clarification.question = "\n".join([*lines, asked.clarification.question])  # type: ignore[union-attr]
    return asked


async def tz_payments(ctx: OpContext, args: PaymentsInput) -> OpResult:
    if args.mode == "favorites":
        return await _favorites(ctx)
    if args.everyone and not args.counterparty_id and not args.query:
        return await _everyone(ctx, args)
    mine = args.model_dump(exclude_none=True)
    cp = await resolve_payee(ctx, PAYMENTS.name, args.counterparty_id, args.query, mine)
    if isinstance(cp, OpResult):
        return cp
    period = _period(ctx, args.period)
    rows = await payments_to(ctx, cp, period.date_from, period.date_to)
    step = ctx.step_id
    span = {"date_from": format_date(period.date_from), "date_to": format_date(period.date_to)}
    if not rows:
        if period.explicit:
            options = [
                call_option(1, T("ask.empty.all_time"), PAYMENTS.name, counterparty_id=cp.id, mode=args.mode),
                call_option(2, T("ask.empty.other_payee"), PAYMENTS.name, mode=args.mode, period=args.period),
            ]
            return choose(PAYMENTS.name, "empty", options, counterparty=cp.name, **span)
        others = [c for c in await payee_book(ctx) if c.id != cp.id]
        if others:
            options = [call_option(i, c.name, PAYMENTS.name, counterparty_id=c.id, mode=args.mode)
                       for i, c in enumerate(others, start=1)]  # fmt: skip
            return choose(PAYMENTS.name, "empty_all", options, counterparty=cp.name)
        line = T("payments.none", counterparty=cp.name)
        return OpResult(summary_lines=[line, T("payments.source")], summary_key="answer", keep_template=True, brief=line)
    result = OpResult(summary_key="answer", keep_template=True)
    result.shown = [shown_of(t) for t, _ in rows[:MAX_ROWS]]
    if period.explicit:
        assume(result, "period", words=args.period or "", **span)
    if args.mode == "latest":
        last, ev = rows[0]
        amount = ctx.facts.money(T("label.last_amount", counterparty=cp.name), last.amount, last.currency, step=step, event=ev)
        when = ctx.facts.date(T("label.last_date"), last.booked_at.date(), step=step, event=ev)
        number = ctx.facts.text(T("label.document"), last.document_id or "", step=step, event=ev)
        result.fact_ids += [amount.id, when.id, number.id]
        accounts, _ = await ctx.gw.tracked("list_accounts")
        account = next((tail(a.iban) for a in accounts if a.id == last.account_id), "")
        result.summary_lines = [
            T("payments.latest", counterparty=cp.name, number=last.document_id or "",
              date=format_date(last.booked_at.date()), amount=format_money(last.amount, last.currency)),
            T("payments.purpose", purpose=last.purpose),
            T("payments.from_account", acc=account),
            T("payments.source"),
        ]  # fmt: skip
        result.brief = result.summary_lines[0]
        result.keep_lines = len(result.summary_lines)
        result.view = ResponseView(headline_fact_id=amount.id, headline_label=T("label.last_amount", counterparty=cp.name))
        return result
    ids: list[str] = []
    total = Z
    for t, ev in rows:
        fact = ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())),
                               t.amount, t.currency, step=step, event=ev)  # fmt: skip
        ids.append(fact.id)
        total += t.amount
    sum_fact = ctx.facts.money(T("label.paid_total", counterparty=cp.name), total, step=step, event=None, source="calc",
                               derived_from=ids, formula=" + ".join(ids))  # fmt: skip
    count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=rows[0][1])
    result.fact_ids += [*ids, sum_fact.id, count.id]
    key = "payments.total" if period.explicit else "payments.total_all"
    head = T(key, counterparty=cp.name, amount=format_money(total), count=count.value, **span)
    result.summary_lines = [head, *(payment_line(t) for t, _ in rows[:MAX_ROWS])]
    if len(rows) > MAX_ROWS:
        result.summary_lines.append(T("payments.more", count=str(len(rows) - MAX_ROWS)))
    result.summary_lines.append(T("payments.source"))
    result.keep_lines = len(result.summary_lines)
    result.brief = head
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=sum_fact.id)
    return result


PAYMENTS = Operation(
    name="tz_payments",
    catalog_no=54,
    risk=RiskClass.READ,
    input_model=PaymentsInput,
    handler=tz_payments,
    description_for_model="Платежи контрагенту: последний (номер, дата, сумма, назначение), список или сумма за период.",
    section="payments",
    example="Найди последний платёж Альфе",
)


# --- прогноз ---------------------------------------------------------------------------------------------------------
class ForecastInput(OpInput):
    mode: Literal["repeat_period", "regular", "amount"] = Field(
        default="regular",
        description="repeat_period — повторить все платежи периода; regular — регулярные платежи; amount — один платёж",
    )
    period: str | None = Field(default=None, max_length=60, description="Период словами: «в ноябре»")
    amount: str | None = Field(default=None, max_length=20, description="Сумма платежа, о котором спрашивают")


async def tz_forecast(ctx: OpContext, args: ForecastInput) -> OpResult:
    step = ctx.step_id
    result = OpResult(summary_key="answer", keep_template=True)
    found = [p for p in await purses(ctx) if p.listed]
    if not found:
        result.summary_lines = [T("money.no_accounts")]
        gap(result, "no_accounts")
        return result
    have: dict[str, Decimal] = {}
    balance_ids: list[str] = []
    for p in found:
        if p.balance is None:
            gap(result, "no_balance", acc=p.name)
            continue
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        balance_ids.append(fact.id)
        have[p.acc.id] = p.balance
    balance = q(sum(have.values(), Z))
    asked = parse_amount(args.amount) if args.amount else None
    if args.mode == "amount" and asked is not None and asked > 0:
        return _one_payment(ctx, result, [p for p in found if p.balance is not None], asked)
    if args.mode == "repeat_period":
        period = resolve_period(args.period or "в прошлом месяце", ctx.today)
        rows = await all_payments(ctx, period.date_from, period.date_to)
        span = T("forecast.span", date_from=format_date(period.date_from), date_to=format_date(period.date_to))
        assume(result, "same_amounts", span=span)
        planned = [(t, acc.id, ev) for t, acc, ev in rows]
        what = T("forecast.what_period", span=span)
    else:
        rows_all = await all_payments(ctx, HISTORY_FROM, ctx.today)
        by_payee: dict[str, list] = {}
        for t, acc, _ in rows_all:  # noqa: B007
            by_payee.setdefault(t.counterparty_id or t.counterparty_name, []).append((t, acc, _))
        regular = [items for items in by_payee.values() if len(items) > 1]
        # не среднее: у каждого повторяющегося получателя берём сумму его последнего платежа
        planned = [(items[0][0], items[0][1].id, items[0][2]) for items in regular]
        what = T("forecast.what_regular")
        assume(result, "regular")
    if not planned:
        key = "forecast.nothing_period" if args.mode == "repeat_period" else "forecast.nothing_regular"
        result.summary_lines = [T(key), T("forecast.balance_only", balance=format_money(balance))]
        gap(result, "no_income")
        return result
    pay_ids = [
        ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())), t.amount,
                        t.currency, step=step, event=ev).id
        for t, _acc, ev in planned
    ]  # fmt: skip
    payments = q(sum((t.amount for t, _, _ in planned), Z))
    rest = q(balance - payments)
    f_bal = ctx.facts.money(T("label.total"), balance, step=step, event=None, source="calc", derived_from=balance_ids,
                            formula=" + ".join(balance_ids))  # fmt: skip
    f_pay = ctx.facts.money(T("label.planned"), payments, step=step, event=None, source="calc", derived_from=pay_ids,
                            formula=" + ".join(pay_ids))  # fmt: skip
    f_cnt = ctx.facts.count(T("label.payments_count"), len(planned), step=step, event=None, source="calc")
    f_rest = ctx.facts.money(T("label.rest"), rest, step=step, event=None, source="calc",
                             derived_from=[f_bal.id, f_pay.id], formula=f"{f_bal.id} − {f_pay.id}")  # fmt: skip
    result.fact_ids += [*balance_ids, f_bal.id, f_pay.id, f_cnt.id, f_rest.id]
    money = {"balance": format_money(balance), "payments": format_money(payments), "count": f_cnt.value, "what": what}
    if rest >= 0:
        lines = [T("forecast.enough", rest=format_money(rest), **money)]
    else:
        lines = [T("forecast.short", lack=format_money(-rest), **money)]
    lines.append(T("forecast.formula", balance=money["balance"], payments=money["payments"], rest=format_money(rest)))
    if args.mode == "regular":
        names = "; ".join(f"{t.counterparty_name} — {format_money(t.amount)}" for t, _, _ in planned[:MAX_ROWS])
        lines.append(T("forecast.regular_list", items=names))
    if len(have) > 1:
        # несколько счетов: хватает ли на каждом счёте, с которого шли платежи
        for p in found:
            if p.balance is None:
                continue
            need = q(sum((t.amount for t, acc_id, _ in planned if acc_id == p.acc.id), Z))
            left = q(p.balance - need)
            key = "forecast.account" if left >= 0 else "forecast.account_short"
            lines.append(T(key, acc=p.name, balance=format_money(p.balance), payments=format_money(need),
                           rest=format_money(left), lack=format_money(-left)))  # fmt: skip
    lines.append(T("forecast.caveat"))
    gap(result, "no_income")
    gap(result, "no_fees")
    result.summary_lines = lines
    result.keep_lines = len(lines)
    result.brief = lines[0]
    result.view = ResponseView(headline_fact_id=f_rest.id, headline_label=T("label.rest"))
    return result


def _one_payment(ctx: OpContext, result: OpResult, own: list, amount: Decimal) -> OpResult:
    """«Хватит ли на платёж 5 000?» — по каждому счёту отдельно: платёж уходит с одного счёта, а не со всех сразу."""
    step = ctx.step_id
    if not own:
        result.summary_lines = [T("forecast.balance_unknown")]
        return result
    f_amt = ctx.facts.money(T("label.payment_amount"), amount, step=step, event=None, source="user")
    best = next((p for p in own if p.balance >= amount), None) or max(own, key=lambda p: p.balance)
    rest = q(best.balance - amount)
    f_bal = ctx.facts.money(T("label.balance", acc=best.name), best.balance, step=step, event=best.event)
    f_rest = ctx.facts.money(T("label.rest" if rest >= 0 else "label.lack"), abs(rest), step=step, event=None,
                             source="calc", derived_from=[f_bal.id, f_amt.id],
                             formula=f"{f_bal.id} − {f_amt.id}" if rest >= 0 else f"{f_amt.id} − {f_bal.id}")  # fmt: skip
    result.fact_ids += [f_amt.id, f_bal.id, f_rest.id]
    values = {"acc": best.name, "balance": format_money(best.balance), "amount": format_money(amount)}
    if rest >= 0:
        lines = [T("forecast.one_enough", rest=format_money(rest), **values)]
    else:
        lines = [T("forecast.one_short", lack=format_money(-rest), **values)]
    for p in own:
        if p is not best:
            lines.append(T("forecast.other_account", acc=p.name, balance=format_money(p.balance)))
    lines.append(T("forecast.caveat"))
    gap(result, "no_income")
    gap(result, "no_fees")
    result.summary_lines = lines
    result.keep_lines = len(lines)
    result.brief = lines[0]
    return result


FORECAST = Operation(
    name="tz_forecast",
    catalog_no=55,
    risk=RiskClass.READ,
    input_model=ForecastInput,
    handler=tz_forecast,
    description_for_model="Хватит ли денег: остаток минус известные списания (платежи периода или регулярные платежи).",
    section="accounts",
    example="Хватит ли денег, если повторить все ноябрьские платежи?",
)

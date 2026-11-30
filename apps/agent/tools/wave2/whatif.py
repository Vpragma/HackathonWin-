"""Расчёт «а если»: сколько принесёт вклад, сколько платить по кредиту, сколько спишется за платёж. Только чтение: числа
считает код по предложениям и предпроверке банка, документ из такого вопроса не готовится (проверяющий с браузером, п. 36, 40)."""

# ruff: noqa: E501  — длинные строки: тексты и подстановки

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.wave2.common import (
    after_fact,
    bank_error_result,
    know_overdraft,
    money,
    pick_account,
    resolve_counterparty,
    rest_text,
    set_view,
    wlabel,
    wt,
)
from apps.common import moneylogic as ml
from apps.common.agent_response import Assumption
from apps.common.bank import BankError, DocStatus, PaymentDraftInput
from apps.common.money import Currency, format_date, parse_amount, q

Z = Decimal("0.00")
TERM_MONTHS_RE = re.compile(r"(\d{1,3})\s*(?:мес|месяц)")


def _rate(value: Decimal) -> str:
    return format(value.normalize(), "f").replace(".", ",")


def months_of(text: str | None) -> int | None:
    low = (text or "").lower().replace("ё", "е")
    if m := TERM_MONTHS_RE.search(low):
        return int(m.group(1))
    if m := re.search(r"(\d{1,2}|два|три)\s*(?:год|лет)", low):
        return {"два": 2, "три": 3}.get(m.group(1)) * 12 if m.group(1) in ("два", "три") else int(m.group(1)) * 12
    return 12 if re.search(r"(?<![а-я])(?:на|за)\s+год(?![а-я])", low) else 6 if re.search(r"полгод", low) else None


def annuity(amount: Decimal, rate_percent: Decimal, months: int) -> Decimal:
    """Равный ежемесячный платёж: проценты на остаток, долг гасится поровну с процентами."""
    r = Decimal(rate_percent) / Decimal(1200)
    if r == 0:
        return q(amount / months)
    factor = (1 + r) ** months
    return q(amount * r * factor / (factor - 1))


async def deposit(ctx: OpContext, amount: Decimal, term: str | None) -> OpResult:
    """«Сколько дадут на депозит, если положу 1000 на 3 месяца»: доход за срок по каждому подходящему предложению."""
    from apps.agent.tools.wave2.deposit import term_days

    result = OpResult(summary_key="answer", keep_template=True)
    try:
        offers, ev = await ctx.gw.tracked("list_deposit_offers")
    except BankError as err:
        return bank_error_result(err)
    offers = [o for o in offers if o.currency is Currency.BYN]
    fit = [o for o in offers if amount >= o.min_amount]
    if not fit:
        least = min((o.min_amount for o in offers), default=None)
        key = "whatif.deposit_none" if least is None else "whatif.deposit_min"
        result.summary_lines = [wt(key, amount=money(amount), least=money(least or Z))]
        if least is not None:
            ctx.facts.money(wlabel("deposit_min"), least, step=ctx.step_id, event=ev)
        return result
    days = term_days(term)
    same = [o for o in fit if o.term_days == days]
    chosen = sorted(same or fit, key=lambda o: (-o.rate_percent, o.term_days))[:3]
    f_amount = ctx.facts.money(texts.label("amount"), amount, step=ctx.step_id, event=None, source="user")
    table: list[str] = []
    lines: list[str] = []
    for o in chosen:
        income = ml.deposit_income(amount, o.rate_percent, o.term_days)
        f_rate = ctx.facts.text(wlabel("deposit_rate"), _rate(o.rate_percent), step=ctx.step_id, event=ev, raw=str(o.rate_percent))
        f_term = ctx.facts.count(wlabel("deposit_term"), o.term_days, step=ctx.step_id, event=ev)
        f_inc = ctx.facts.money(wlabel("deposit_income", offer=o.title), income, step=ctx.step_id, event=None, source="calc",
                                derived_from=[f_amount.id, f_rate.id, f_term.id],
                                formula=f"{f_amount.id} × {f_rate.id} % × {f_term.id} / 365")  # fmt: skip
        ctx.facts.money(wlabel("deposit_back"), amount + income, step=ctx.step_id, event=None, source="calc")
        until = ctx.today + timedelta(days=o.term_days)
        ctx.facts.date(wlabel("deposit_until"), until, step=ctx.step_id, event=None, source="calc")
        table.append(f_inc.id)
        lines.append(wt("whatif.deposit_line", offer=o.title, amount=money(amount), days=o.term_days, rate=_rate(o.rate_percent),
                        income=money(income), back=money(amount + income), until=format_date(until)))  # fmt: skip
    if days is not None and not same:
        lines.insert(0, wt("whatif.deposit_no_term"))
    result.summary_lines = [*lines, wt("whatif.deposit_offer")]
    result.assumptions.append(Assumption(kind="other", text=wt("whatif.deposit_assumption")))
    if len(table) > 1:
        set_view(ctx, result, table[0], table)
    result.brief = lines[0]
    result.data_for_model = {"offers": [{"title": o.title, "rate": str(o.rate_percent), "days": o.term_days} for o in chosen]}
    return result


async def credit(ctx: OpContext, amount: Decimal, term: str | None) -> OpResult:
    """«Сколько платить в месяц, если взять 5000»: по ставке предложения банка; точные условия банк назовёт по заявке."""
    result = OpResult(summary_key="answer", keep_template=True)
    try:
        offers, ev = await ctx.gw.tracked("list_credit_offers")
    except BankError as err:
        return bank_error_result(err)
    offer = next((o for o in offers if o.kind == "credit"), None)
    if offer is None:
        result.summary_lines = [wt("whatif.credit_none")]
        return result
    ctx.facts.money(texts.label("amount"), amount, step=ctx.step_id, event=None, source="user")
    ctx.facts.money(wlabel("credit_limit"), offer.limit, offer.currency, step=ctx.step_id, event=ev)
    ctx.facts.text(wlabel("credit_rate"), _rate(offer.rate_percent), step=ctx.step_id, event=ev, raw=str(offer.rate_percent))
    if amount > offer.limit:
        result.summary_lines = [wt("whatif.credit_over", amount=money(amount), limit=money(offer.limit))]
        return result
    said = months_of(term)
    months = min(said or offer.term_months or 12, 120)
    pay = annuity(amount, offer.rate_percent, months)
    ctx.facts.count(wlabel("credit_months"), months, step=ctx.step_id, event=None if said else ev, source="user" if said else "bank")
    f_pay = ctx.facts.money(wlabel("credit_payment"), pay, step=ctx.step_id, event=None, source="calc")
    over = q(pay * months - amount)
    ctx.facts.money(wlabel("credit_over"), over, step=ctx.step_id, event=None, source="calc")
    result.fact_ids.append(f_pay.id)
    result.summary_lines = [
        wt("whatif.credit_line", amount=money(amount), months=months, rate=_rate(offer.rate_percent), pay=money(pay), over=money(over)),
        wt("whatif.credit_note"),
    ]
    if said is None:
        result.assumptions.append(Assumption(kind="other", text=wt("whatif.credit_term", months=months)))
    result.brief = result.summary_lines[0]
    result.data_for_model = {"payment": f"{pay:.2f}", "months": months, "rate": str(offer.rate_percent)}
    return result


def _without_fee(ctx: OpContext, result: OpResult, name: str, account: str, amount: Decimal, available: Decimal,
                 source: tuple[str, str | None]) -> OpResult:  # fmt: skip
    """Банк комиссию заранее не называет: остаток считаем без неё и говорим об этом — нуля вместо комиссии не бывает."""
    f_sum, ev = source
    f_av = ctx.facts.money(texts.label("available_on", account=account), available, step=ctx.step_id, event=ev)
    after = q(available - amount)
    f_after = ctx.facts.money(texts.label("shortfall") if after < 0 else wlabel("after_payment"), abs(after),
                              step=ctx.step_id, event=None, source="calc", derived_from=[f_av.id, f_sum],
                              formula=f"{f_av.id} − {f_sum}")  # fmt: skip
    result.fact_ids += [f_sum, f_av.id, f_after.id]
    key = "whatif.payment_line_no_fee" if after >= 0 else "whatif.payment_short_no_fee"
    line = wt(key, counterparty=name, amount=money(amount), after=money(abs(after)))
    result.summary_lines = [line, wt("whatif.payment_offer")]
    result.brief = line
    result.data_for_model = {"amount": f"{amount:.2f}", "fee_note": texts.t("after_payment.fee_later")}
    return result


async def payment(ctx: OpContext, amount: Decimal, counterparty: str | None) -> OpResult:
    """«Сколько спишется, если заплатить Ковалёву 500»: сумма, комиссия и остаток — предпроверкой банка, без документа."""
    result = OpResult(summary_key="answer", keep_template=True)
    cp = await resolve_counterparty(ctx, counterparty, "get_tariffs_and_limits")
    if isinstance(cp, OpResult):
        return cp
    acc = await pick_account(ctx, None, Currency.BYN, "get_tariffs_and_limits")
    if isinstance(acc, OpResult):
        return acc
    probe = PaymentDraftInput(from_account_id=acc.id, counterparty_id=cp.id, amount=amount, currency=Currency.BYN,
                              purpose=texts.t("purpose_templates.own"))  # fmt: skip
    try:
        bal, ev_bal = await ctx.gw.tracked("get_balance", acc.id)
        pre, ev = await ctx.gw.tracked("precheck_payment", probe)
    except BankError as err:
        return bank_error_result(err, counterparty=cp.name)
    f_sum = ctx.facts.money(texts.label("amount"), amount, step=ctx.step_id, event=None, source="user")
    if not pre.fee_known:
        return _without_fee(ctx, result, cp.name, acc.title, amount, bal.available, (f_sum.id, ev_bal))
    await know_overdraft(ctx, acc, bal)
    f_fee = ctx.facts.money(texts.label("fee"), pre.fee, step=ctx.step_id, event=ev)
    f_av = ctx.facts.money(texts.label("available_on", account=acc.title), bal.available, step=ctx.step_id, event=ev_bal)
    total, after = q(amount + pre.fee), q(bal.available - amount - pre.fee)
    f_total = ctx.facts.money(texts.label("total"), total, step=ctx.step_id, event=None, source="calc",
                              derived_from=[f_sum.id, f_fee.id], formula=f"{f_sum.id} + {f_fee.id}")  # fmt: skip
    result.fact_ids += [f_sum.id, f_fee.id, f_total.id, f_av.id]
    key = "whatif.payment_line" if after >= 0 else "whatif.payment_short"
    line = wt(key, counterparty=cp.name, amount=money(amount), fee=money(pre.fee), total=money(total), after=money(abs(after)))
    if after >= 0 and ctx.overdraft:
        # в «доступно» этого банка есть овердрафт: «останется» — о своих деньгах, как в самом платеже (круг 3, С14)
        after_fact(ctx, result, after)
        line = wt("whatif.payment_sum", counterparty=cp.name, amount=money(amount), fee=money(pre.fee), total=money(total))
        line += " " + rest_text(after, Currency.BYN, ctx.overdraft)
    else:
        label = texts.label("shortfall") if after < 0 else wlabel("after_payment")
        ctx.facts.money(label, abs(after), step=ctx.step_id, event=None, source="calc")
    result.summary_lines = [line, wt("whatif.payment_offer")]
    from apps.agent.core import intent

    if intent.about_payment(ctx.session.message or "") == "enough":
        # «а если заплачу Бондарю 100, хватит?» — первой строкой ответ на вопрос
        if after >= 0 and ctx.overdraft:
            result.summary_lines[0] = wt("whatif.payment_sum", counterparty=cp.name, amount=money(amount), fee=money(pre.fee),
                                         total=money(total))  # fmt: skip
            result.summary_lines.insert(0, wt("whatif.enough_own", rest=rest_text(after, Currency.BYN, ctx.overdraft)))
        else:
            # хватает: сумма, комиссия и остаток — одной строкой, чтобы рядом поместилось, что делать дальше (предел ответа — две строки)
            whole = {"counterparty": cp.name, "fee": money(pre.fee), "total": money(total), "after": money(abs(after))}
            result.summary_lines.insert(0, wt("whatif.enough_yes" if after >= 0 else "whatif.enough_no", **whole))
            if after >= 0:
                result.summary_lines.pop(1)
    result.brief = result.summary_lines[0]
    result.data_for_model = {"amount": f"{amount:.2f}", "fee": f"{pre.fee:.2f}", "total": f"{total:.2f}"}
    return result


async def answer(ctx: OpContext, about: str, amount: str | None, term: str | None, counterparty: str | None) -> OpResult:
    value = parse_amount(str(amount or ""))
    if value is None or value <= 0:
        result = OpResult(summary_key="answer", keep_template=True)
        result.summary_lines = [wt("whatif.no_amount")]
        return result
    if about == "deposit":
        result = await deposit(ctx, value, term)
    elif about == "credit":
        result = await credit(ctx, value, term)
    else:
        result = await payment(ctx, value, counterparty)
    await _still_waiting(ctx, about, result)
    return result


KINDS = {"deposit": "deposit_order", "credit": "request", "payment": "payment_order"}


async def _still_waiting(ctx: OpContext, about: str, result: OpResult) -> None:
    """«А скока процентов набежит за 3 месяца?» при ждущей заявке: «это расчёт, документа нет» было бы неправдой — заявка есть и
    по-прежнему ждёт подписи (круг 3, А15)."""
    if result.status != "ok" or not result.summary_lines:
        return
    for doc_id in reversed(list(ctx.session.drafts)):
        try:
            doc = await ctx.gw.get_document(doc_id)
        except BankError:
            continue
        if doc.type != KINDS[about] or doc.status not in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE) or doc.amount is None:
            continue
        ctx.facts.text(wlabel("waiting_number"), doc.number, step=ctx.step_id, event=ctx.gw.last_event_id)
        ctx.facts.money(texts.label("amount"), doc.amount, doc.currency, step=ctx.step_id, event=ctx.gw.last_event_id)
        result.summary_lines[-1] = wt(f"whatif.waiting_{about}", number=doc.number, amount=money(doc.amount, doc.currency))
        return

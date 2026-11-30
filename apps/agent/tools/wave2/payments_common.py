"""Общее для черновиков-платежей второй волны: предпроверка в банке (комиссию и нехватку считает банк, Р-13)
и создание платёжного поручения один раз."""

from __future__ import annotations

from decimal import Decimal

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.cost import cost_of
from apps.agent.tools.payable import payable
from apps.agent.tools.rules import rule_checks
from apps.agent.tools.wave2.common import (
    after_fact,
    check,
    enough_check,
    know_overdraft,
    money,
    own_money,
)
from apps.common.bank import Account, BankError, BankErrorCode, Counterparty, Document, PaymentDraftInput, Precheck
from apps.common.money import q


async def precheck_or_error(ctx: OpContext, draft: PaymentDraftInput, account: Account, cp: Counterparty,
                            result: OpResult) -> tuple[Precheck, str | None] | OpResult:  # fmt: skip
    """Предпроверка: при нехватке денег или лимите черновик не создаётся — объясняем и предлагаем выход."""
    try:
        pre, ev = await ctx.gw.tracked("precheck_payment", draft)
    except BankError as err:
        return OpResult(status="error", error=explain_bank_error(err, values={"account": account.title}))
    step = ctx.step_id
    await know_overdraft(ctx, account)
    f_avail = ctx.facts.money(texts.label("available_on", account=account.title), pre.available, step=step,
                              event=ev)  # fmt: skip
    total_ids = []
    if pre.fee_known:
        total_ids = [ctx.facts.money(texts.label("total"), pre.total_debit, step=step, event=ev).id]
    values = {"amount": money(draft.amount), "fee": money(pre.fee), "required": money(pre.total_debit),
              "available": money(pre.available), "account": account.title, "counterparty": cp.name}  # fmt: skip
    if pre.account_status != "active":
        err = BankError(BankErrorCode.ACCOUNT_BLOCKED, details={"account_id": account.id, "reason": "bank_block"})
        return OpResult(status="error", checks=[check("account_status", "failed", reason="")],
                        error=explain_bank_error(err, values={"account": account.title}))  # fmt: skip
    if pre.shortfall > 0:
        f_short = ctx.facts.money(texts.label("shortfall"), pre.shortfall, step=step, event=ev)
        values["shortfall"] = money(pre.shortfall)
        max_amount = payable(pre)
        if max_amount > 0:
            values["max_amount"] = money(max_amount)
        info = explain_bank_error(BankError(BankErrorCode.INSUFFICIENT_FUNDS), values=values)
        if not pre.fee_known:
            info.why = texts.t("error_parts.no_money_no_fee", **values)
        info.next = [o for o in info.next if o.id != "reduce_amount" or max_amount > 0]
        return OpResult(status="error", error=info, fact_ids=[f_short.id, f_avail.id, *total_ids],
                        checks=[check("balance_with_fee", "failed" if pre.fee_known else "failed_no_fee", [f_short.id],
                                      **values)])  # fmt: skip
    for lim in pre.limits:
        if not lim.ok:
            err = BankError(BankErrorCode.LIMIT_EXCEEDED, details={"limit_kind": lim.kind, "reason": lim.kind})
            return OpResult(status="error", error=explain_bank_error(err, values={
                **values, "limit_name": texts.t_or(f"limit_names.{lim.kind}", lim.kind),
                "limit": money(lim.limit) if lim.limit is not None else ""}))  # fmt: skip
    result.checks.append(enough_check(ctx, pre.available, pre.total_debit, [f_avail.id, *total_ids],
                                      fee_known=pre.fee_known))  # fmt: skip
    if cp.is_new:
        result.checks.append(check("new_payee", "warning"))
    # свои правила человека (операция 32) — как и в обычном платеже: предупреждение в карточке, решает человек
    result.checks += await rule_checks(ctx, cp, draft.amount, own_money(ctx, pre.available - pre.total_debit))
    result.fact_ids += [f_avail.id, *total_ids]
    return pre, ev


def after_balance(ctx: OpContext, pre: Precheck, result: OpResult, doc: Document | None = None) -> Decimal:
    """«На счёте останется …», с овердрафтом — сколько своих. Комиссию банк назвал только в документе (`doc`) — берём
    оттуда; не назвал и там — так и говорим."""
    amount = q(pre.total_debit - pre.fee)
    cost = cost_of(pre, doc, amount)
    if cost.late and cost.fee is not None and cost.total is not None:
        for key, value in (("fee", cost.fee), ("total", cost.total)):
            f = ctx.facts.money(texts.label(key), value, step=ctx.step_id, event=ctx.gw.last_event_id)
            result.fact_ids.append(f.id)
        if cost.shortfall:
            ctx.facts.money(texts.label("shortfall"), cost.shortfall, step=ctx.step_id, event=None, source="calc")
    after_fact(ctx, result, cost.after)
    result.summary_lines.append(cost.line(amount, overdraft=ctx.overdraft))
    return cost.after

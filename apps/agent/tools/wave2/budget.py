"""Операция 19: платёж в бюджет (DRAFT, кодом). Сумма и получатель — строго из календаря обязательных платежей
банка, помощник их не вычисляет; банк сверяет их ещё раз по obligation_id."""

from __future__ import annotations

from datetime import timedelta

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    bank_error_result,
    clarify,
    create_payment_once,
    document_result,
    money,
    not_found,
    pick_account,
    wlabel,
    wt,
)
from apps.agent.tools.wave2.payments_common import after_balance, precheck_or_error
from apps.common.agent_response import Option
from apps.common.bank import BankError, PaymentDraftInput
from apps.common.money import Currency, format_date
from apps.common.operations import RiskClass

KIND_WORDS = (
    ("fszn", ("фсзн", "взнос", "соцстрах", "пенсион")),
    ("tax", ("налог", "подоходн", "имнс", "падаходн", "падатак", "падатк")),
)


class BudgetPaymentInput(OpInput):
    obligation_id: str | None = Field(default=None, description="Обязательный платёж obl_… из календаря")
    query: str | None = Field(default=None, description="Что оплатить словами: «подоходный за квартал», «ФСЗН»")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")


def select(obligations: list, query: str) -> list:
    """Отбор по словам человека: вид платежа (налог или ФСЗН) и совпавшие слова названия. Код, не модель."""
    low = (query or "").lower().replace("ё", "е")
    kinds = {k for k, words in KIND_WORDS if any(w in low for w in words)}
    rows = [o for o in obligations if not kinds or o.kind in kinds]
    stems = [w[:6] for w in low.replace(",", " ").split() if len(w) >= 5]

    def score(o) -> int:
        title = o.title.lower().replace("ё", "е")
        return sum(1 for s in stems if s in title)

    best = max((score(o) for o in rows), default=0)
    return [o for o in rows if score(o) == best] if best else rows


async def create_budget_payment(ctx: OpContext, args: BudgetPaymentInput) -> OpResult:
    result = OpResult()
    obligations, ev = await ctx.gw.tracked("list_obligations", ctx.today - timedelta(days=60),
                                           ctx.today + timedelta(days=120))  # fmt: skip
    open_ = [o for o in obligations if o.status != "paid"]
    wanted = ctx.session.resolved.get("obligation_id") or args.obligation_id
    if wanted:
        found = [o for o in open_ if o.id == wanted]
    else:
        found = select(open_, args.query or "")
    if not found:
        return not_found("obligation", args.query or "")
    if len(found) > 1:
        options = [Option(id=f"o{i}", label=wt("clarify.obligation.option", obligation=o.title, amount=money(o.amount),
                                               due_date=format_date(o.due_date)), payload={"obligation_id": o.id})
                   for i, o in enumerate(found, start=1)]  # fmt: skip
        return clarify("other", "obligation", options, "create_budget_payment")
    obl = found[0]
    cp = await ctx.gw.get_counterparty(obl.recipient_id)
    ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_budget_payment", result)
    if isinstance(acc, OpResult):
        return acc
    step = ctx.step_id
    f_obl = ctx.facts.text(wlabel("obligation"), obl.title, step=step, event=ev)
    f_amt = ctx.facts.money(texts.label("amount"), obl.amount, step=step, event=ev)
    f_due = ctx.facts.date(wlabel("due_date"), obl.due_date, step=step, event=ev)
    result.fact_ids += [f_obl.id, f_amt.id, f_due.id]
    draft = PaymentDraftInput(from_account_id=acc.id, counterparty_id=cp.id, amount=obl.amount, currency=Currency.BYN,
                              purpose=obl.title[:210], obligation_id=obl.id)  # fmt: skip
    checked = await precheck_or_error(ctx, draft, acc, cp, result)
    if isinstance(checked, OpResult):
        return checked
    pre, _ = checked
    try:
        doc = await create_payment_once(ctx, "create_budget_payment", draft)
    except BankError as err:
        return bank_error_result(err, counterparty=cp.name)
    after_balance(ctx, pre, result, doc)
    brief = texts.t("operations.create_budget_payment.brief", obligation=obl.title, amount=money(obl.amount),
                    counterparty=cp.name)  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_budget_payment",
    catalog_no=19,
    risk=RiskClass.DRAFT,
    input_model=BudgetPaymentInput,
    handler=create_budget_payment,
    description_for_model=(
        "Платёж в бюджет или ФСЗН по календарю обязательных платежей банка: сумму и реквизиты берёт код из "
        "календаря, сам ничего не рассчитывай. Вызывай на «заплати подоходный за квартал», «оплати ФСЗН»."
    ),
    section="budget",
    wave=2,
    example="Заплати подоходный за квартал",
    intent=(
        r"(заплати|оплати|уплати|перечисли|закинь|заплаци|аплаци)\w*\s+(\w+\s+)?(налог|подоходн|падаходн|п"
        r"адатак|взнос|фсзн|имнс|в\s+бюджет)|в\s+налогов"
    ),
)

"""Операция 27: депозит (DRAFT, кодом). Ставку и срок берём из предложений банка; срок не назван — вопрос."""

from __future__ import annotations

import re
from datetime import timedelta

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    ask_amount,
    bad_input,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    funds_or_error,
    money,
    pick_account,
    remaining_line,
    wlabel,
    wt,
)
from apps.common.agent_response import Option
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import Currency, format_date
from apps.common.operations import RiskClass

# «на шесть месяцев», «на год» — не месяц: срока нет среди предложений банка — помощник спросит, а не возьмёт похожий
TERM_WORDS = (
    (r"полгода|паўгода|паугода|(?<!\d)6\s+мес|(?:шесть|шэсць)\s+мес", 180),
    (r"(?<!\d)12\s+мес|(?<![а-я])год(?![а-я]{2,})", 365),
    (r"(?:три|тры)\s+мес|(?<!\d)3\s+мес|квартал", 90),
    (r"(?:^|на\s+|(?<!\d)1\s+|один\s+|адзін\s+)месяц(?!\w)|^месяц", 30),
)


class DepositOrderInput(OpInput):
    amount: str | None = Field(default=None, description="Сумма, как назвал человек")
    term: str | None = Field(default=None, description="Срок словами: «на месяц», «на три месяца»")
    offer_id: str | None = Field(default=None, description="Депозитное предложение dpo_…, если выбрано")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")


def term_days(text: str | None) -> int | None:
    low = (text or "").lower()
    m = re.search(r"(\d{1,3})\s*д", low)
    if m:
        return int(m.group(1))
    for rx, days in TERM_WORDS:
        if re.search(rx, low):
            return days
    return None


async def create_deposit_order(ctx: OpContext, args: DepositOrderInput) -> OpResult:
    result = OpResult()
    amount = amount_of(ctx, args.amount, operation="create_deposit_order")
    if isinstance(amount, OpResult):
        return amount
    if amount is None:
        return ask_amount("create_deposit_order", "question_deposit")
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_deposit_order", result)
    if isinstance(acc, OpResult):
        return acc
    offers, ev = await ctx.gw.tracked("list_deposit_offers")
    offers = [o for o in offers if o.currency.value == acc.currency.value and amount >= o.min_amount]
    wanted = ctx.session.resolved.get("offer_id") or args.offer_id
    if wanted:
        offers = [o for o in offers if o.id == wanted]
    else:
        days = term_days(args.term)
        if days is not None:
            exact = [o for o in offers if o.term_days == days and not o.early_withdrawal]
            offers = exact or [o for o in offers if o.term_days == days] or offers
    if not offers:
        return bad_input("amount", "below_minimum")
    if len(offers) > 1:
        options = [Option(id=f"o{i}", label=wt("clarify.deposit_offer.option", offer=o.title,
                                                rate=str(o.rate_percent).replace(".", ","), term=o.term_days),
                          payload={"offer_id": o.id}) for i, o in enumerate(offers, start=1)]  # fmt: skip
        return clarify("other", "deposit_offer", options, "create_deposit_order")
    offer = offers[0]
    after = await funds_or_error(ctx, acc, amount, result)
    if isinstance(after, OpResult):
        return after
    draft = DocumentDraftInput(type="deposit_order", from_account_id=acc.id, amount=amount, currency=Currency.BYN,
                               details={"offer_id": offer.id})  # fmt: skip
    try:
        doc = await create_document_once(ctx, "create_deposit_order", draft)
    except BankError as err:
        return bank_error_result(err, account=acc.title)
    step = ctx.step_id
    until = ctx.today + timedelta(days=offer.term_days)
    f_rate = ctx.facts.text(wlabel("deposit_rate"), str(offer.rate_percent).replace(".", ","), step=step, event=ev,
                            raw=str(offer.rate_percent))  # fmt: skip
    f_term = ctx.facts.count(wlabel("deposit_term"), offer.term_days, step=step, event=ev)
    f_until = ctx.facts.date(wlabel("deposit_until"), until, step=step, event=None, source="calc")
    result.fact_ids += [f_rate.id, f_term.id, f_until.id]
    remaining_line(ctx, result, after, doc=doc)
    brief = texts.t("operations.create_deposit_order.brief", amount=money(amount), date=format_date(until),
                    rate=f"{str(offer.rate_percent).replace('.', ',')} %")  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_deposit_order",
    catalog_no=27,
    risk=RiskClass.DRAFT,
    input_model=DepositOrderInput,
    handler=create_deposit_order,
    description_for_model=(
        "Заявка на депозит по предложениям банка: сумма и срок. Ставку берёт банк. Подтверждает человек кодом. "
        "«Положи свободные 3 000 на месяц»."
    ),
    section="products",
    wave=2,
    example="Положи свободные 3 000 на месяц",
    intent=(
        r"(положи|открой|размести|оформи|закинь|пакладзи)\w*\s+.{0,40}(депозит|дэпазит|вклад)|положи\s+сво"
        r"бодн"
    ),
)

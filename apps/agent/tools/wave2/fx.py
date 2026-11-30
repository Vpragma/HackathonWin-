"""Операция 25: курсы и конвертация (DRAFT, кодом). Курс и вторую сумму считает банк и пишет в документ (Р-40);
без суммы — только курсы банка."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    create_document_once,
    document_result,
    funds_or_error,
    money,
    not_found,
    remaining_line,
    wlabel,
    wt,
)
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.bank_wave2 import validate_details
from apps.common.money import Currency, format_date, format_money, q
from apps.common.operations import RiskClass


class FxOrderInput(OpInput):
    currency: Literal["USD", "EUR"] = Field(default="USD", description="Валюта сделки")
    amount: str | None = Field(default=None, description="Сумма в этой валюте, как назвал человек; нет — только курс")
    side: Literal["buy", "sell"] = Field(default="buy", description="buy — купить валюту, sell — продать")


async def create_fx_order(ctx: OpContext, args: FxOrderInput) -> OpResult:
    result = OpResult()
    step = ctx.step_id
    rates, ev_r = await ctx.gw.tracked("get_fx_rates")
    rate = next((r for r in rates if r.currency.value == args.currency), None)
    if rate is None:
        return not_found("currency")
    amount = amount_of(ctx, args.amount, operation="create_fx_order")
    if isinstance(amount, OpResult):
        return amount
    if amount is None:
        result.summary_key = "answer"
        f = ctx.facts.text(wlabel("rate"), f"{rate.sell}", step=step, event=ev_r, raw=str(rate.sell))
        result.fact_ids.append(f.id)
        result.brief = wt("steps.fx_rate", currency=args.currency, buy=str(rate.buy).replace(".", ","),
                          sell=str(rate.sell).replace(".", ","))  # fmt: skip
        result.summary_lines.insert(0, result.brief)
        return result
    accounts, _ = await ctx.gw.tracked("list_accounts")
    byn = next((a for a in accounts if a.currency == Currency.BYN and a.kind == "current" and a.status == "active"),
               None)  # fmt: skip
    fx = next((a for a in accounts if a.currency.value == args.currency and a.status == "active"), None)
    if byn is None or fx is None:
        return not_found("account")
    src, dst = (byn, fx) if args.side == "buy" else (fx, byn)
    debit = q(amount * rate.sell) if args.side == "buy" else amount  # покупка валюты — по курсу продажи банка
    after = await funds_or_error(ctx, src, debit, result)
    if isinstance(after, OpResult):
        return after
    details = {"amount_side": args.side}
    validate_details("fx_order", details)
    draft = DocumentDraftInput(type="fx_order", from_account_id=src.id, to_account_id=dst.id, amount=amount,
                               currency=Currency(args.currency), details=details)  # fmt: skip
    try:
        doc = await create_document_once(ctx, "create_fx_order", draft)
    except BankError as err:
        return bank_error_result(err, account=src.title)
    d = doc.details
    bank_rate = d.get("rate", str(rate.sell if args.side == "buy" else rate.buy))
    sell = d.get("sell_amount")
    buy = d.get("buy_amount")
    ev_doc = ctx.gw.last_event_id
    f_rate = ctx.facts.text(wlabel("rate"), str(bank_rate).replace(".", ","), step=step, event=ev_doc,
                            raw=str(bank_rate))  # fmt: skip
    result.fact_ids.append(f_rate.id)
    sell_text = format_money(sell, d.get("sell_currency", src.currency.value)) if sell else money(doc.amount or 0)
    buy_text = format_money(buy, d.get("buy_currency", dst.currency.value)) if buy else money(amount, args.currency)
    if sell:
        result.fact_ids.append(ctx.facts.money(wlabel("sell_amount"), sell, d.get("sell_currency", "BYN"), step=step,
                                               event=ev_doc).id)  # fmt: skip
    if buy:
        result.fact_ids.append(ctx.facts.money(wlabel("buy_amount"), buy, d.get("buy_currency", args.currency),
                                               step=step, event=ev_doc).id)  # fmt: skip
    if doc.amount is not None:
        remaining_line(ctx, result, q(after + debit - doc.amount), src.currency)
    brief = texts.t("operations.create_fx_order.brief", buy_amount=buy_text, rate=str(bank_rate).replace(".", ","),
                    date=format_date(ctx.today), sell_amount=sell_text)  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_fx_order",
    catalog_no=25,
    risk=RiskClass.DRAFT,
    input_model=FxOrderInput,
    handler=create_fx_order,
    description_for_model=(
        "Курсы банка и заявка на покупку или продажу валюты между расчётным счётом BYN и валютным счётом. "
        "Курс и вторую сумму считает банк. Без суммы — только курсы. «Купи 500 долларов», «какой курс доллара»."
    ),
    section="products",
    wave=2,
    example="Купи 500 долларов",
    intent=(
        r"(купи|продай|прадай|обменяй|поменяй|абмяняй|памяняй)\w*\s+.{0,30}?(доллар|даляр|бакс|евро|еуро|еура|валют"
        r"|usd|eur|\$|€|рубл\w*\s+росс)|конверт|(купи|продай|прадай)\w*\s+(\d|сотк|тыс|пар\w*\s+тыс)"
    ),
)

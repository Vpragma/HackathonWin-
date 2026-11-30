"""Операции 45–47: справочные чтения, на которые раньше «ответить было нечем» (docs/13, раздел 4, пункт 4):
курсы валют банка, мои бизнес-карты, мои реквизиты. Только READ: денег не двигают, документов не создают.

Все числа — из ответа банка (факты с источником); ответ короткий — главное одной-двумя строками, остальное
таблицей под ответом.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import ResponseView
from apps.common.bank import BankError
from apps.common.money import format_money
from apps.common.operations import RiskClass


def _rate(value: Decimal) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",")


# --- курсы валют ------------------------------------------------------------------------------------------------
IF_WORD_RE = re.compile(r"(?i)(?<![а-яё])(?:если|кали|прода|купить|куплю|обменя)")


class FxRatesInput(OpInput):
    currency: Literal["USD", "EUR"] | None = Field(default=None, description="Одна валюта; не указана — все")
    amount: str | None = Field(
        default=None, description="Сколько стоит эта сумма в валюте по курсу банка: «300» для «300 долларов в рублях»"
    )
    side: Literal["sell", "buy"] = Field(
        default="sell", description="sell — клиент продаёт валюту (курс покупки банка), buy — покупает"
    )


async def get_fx_rates(ctx: OpContext, args: FxRatesInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    try:
        rates, ev = await ctx.gw.tracked("get_fx_rates")
    except BankError as err:
        from apps.agent.tools.wave2.common import bank_error_result

        return bank_error_result(err)
    if args.currency:
        rates = [r for r in rates if r.currency.value == args.currency]
    table: list[str] = []
    lines: list[str] = []
    rows = []
    for r in rates:
        cur = r.currency.value
        f_buy = ctx.facts.text(
            texts.label("fx_buy", currency=cur), _rate(r.buy), step=ctx.step_id, event=ev, raw=str(r.buy)
        )
        f_sell = ctx.facts.text(
            texts.label("fx_sell", currency=cur), _rate(r.sell), step=ctx.step_id, event=ev, raw=str(r.sell)
        )
        table += [f_buy.id, f_sell.id]
        lines.append(texts.t("step_results.fx_rate_line", currency=cur, buy=_rate(r.buy), sell=_rate(r.sell)))
        rows.append({"currency": cur, "bank_buys": str(r.buy), "bank_sells": str(r.sell)})
    if args.amount and len(rates) == 1:
        # «сколько будет 300 долларов в рублях» — по курсу покупки банка (банк покупает валюту у клиента)
        try:
            amount = Decimal(str(args.amount).replace(" ", "").replace(",", "."))
        except ArithmeticError:
            amount = None
        if amount is not None and amount > 0:
            rate = rates[0].sell if args.side == "buy" else rates[0].buy
            byn = (amount * rate).quantize(Decimal("0.01"))
            ctx.facts.money(
                texts.label("amount"), amount, rates[0].currency.value, step=ctx.step_id, event=None, source="user"
            )
            f = ctx.facts.money(
                texts.label("fx_converted", amount=format_money(amount, rates[0].currency)),
                byn,
                "BYN",
                step=ctx.step_id,
                event=None,
                source="calc",
            )
            table.insert(0, f.id)
            lines.insert(
                0,
                texts.t(
                    "step_results.fx_bought" if args.side == "buy" else "step_results.fx_converted",
                    amount=format_money(amount, rates[0].currency), rate=_rate(rate), byn=format_money(byn),
                ),
            )  # fmt: skip
            if IF_WORD_RE.search(ctx.session.message or ""):
                accounts, _, given = await ctx.gw.optional("list_accounts", default=[])
                mine = any(a.currency == rates[0].currency and a.status == "active" for a in accounts)
                key = "fx_offer" if mine or not given else "fx_no_account"
                lines.insert(1, texts.t(f"step_results.{key}", currency=rates[0].currency.value))
    if not lines:
        result.summary_lines = [texts.t("step_results.fx_none")]
        return result
    result.summary_lines = lines[:2]
    result.view = ResponseView(table_fact_ids=table) if len(rows) > 1 else None
    result.brief = texts.t("operations.get_fx_rates.brief", count=len(rows))
    result.data_for_model = {"rates": rows, "note": "Курсы — банка; продать валюту банку — по курсу «покупает»."}
    return result


FX_OPERATION = Operation(
    name="get_fx_rates",
    catalog_no=45,
    risk=RiskClass.READ,
    input_model=FxRatesInput,
    handler=get_fx_rates,
    description_for_model=(
        "Курсы валют банка сегодня: по какому курсу банк покупает и продаёт доллары и евро; сколько будет сумма в "
        "валюте в рублях. Вызывай на «какой курс доллара», «почём евро», «сколько будет 300 долларов в рублях». "
        "Купить или продать валюту — другая операция. «А долларов сколько?», «сколько евро на счёте» — это остаток "
        "валютного счёта (get_balances), а не курс."
    ),
    section="products",
    example="Какой курс доллара?",
)


# --- мои карты --------------------------------------------------------------------------------------------------
class ListCardsInput(OpInput):
    pass


async def list_cards(ctx: OpContext, args: ListCardsInput) -> OpResult:  # noqa: ARG001 — у операции нет аргументов
    result = OpResult(summary_key="answer", keep_template=True)
    try:
        cards, ev = await ctx.gw.tracked("list_cards")
    except BankError as err:
        from apps.agent.tools.wave2.common import bank_error_result

        return bank_error_result(err)
    if not cards:
        result.summary_lines = [texts.t("step_results.cards_none")]
        return result
    table: list[str] = []
    items: list[str] = []
    rows = []
    for c in cards:
        status = texts.t_or(f"card_status.{c.status}", c.status)
        f_card = ctx.facts.text(texts.label("card"), c.masked_number, step=ctx.step_id, event=ev)
        table.append(f_card.id)
        limit = ""
        if c.daily_limit is not None:
            f_lim = ctx.facts.money(texts.label("card_limit"), c.daily_limit, c.currency, step=ctx.step_id, event=ev)
            table.append(f_lim.id)
            limit = format_money(c.daily_limit, c.currency)
        items.append(
            texts.t("step_results.card_item", title=c.title, card=c.masked_number, status=status.lower(), limit=limit)
            if limit
            else texts.t("step_results.card_item_no_limit", title=c.title, card=c.masked_number, status=status.lower())
        )
        rows.append({"card_id": c.id, "title": c.title, "masked": c.masked_number, "status": c.status, "limit": limit})
    head = texts.t("step_results.cards_count", count=len(cards))
    result.summary_lines = [head, *items[:1]] if len(items) == 1 else [head, "; ".join(items[:3])]
    result.view = ResponseView(table_fact_ids=table)
    result.brief = head
    result.data_for_model = {"cards": rows}
    return result


CARDS_OPERATION = Operation(
    name="list_cards",
    catalog_no=46,
    risk=RiskClass.READ,
    input_model=ListCardsInput,
    handler=list_cards,
    description_for_model=(
        "Мои бизнес-карты: маскированный номер, статус, дневной лимит. Вызывай на «какие у меня карты», "
        "«какой лимит по карте», «карта заблокирована?». Заблокировать или сменить лимит — другая операция."
    ),
    section="products",
    example="Какие у меня карты?",
)


# --- мои реквизиты ----------------------------------------------------------------------------------------------
class RequisitesInput(OpInput):
    currency: Literal["BYN", "USD", "EUR"] | None = Field(
        default=None, description="Счёт в этой валюте; не указана — все"
    )


async def get_my_requisites(ctx: OpContext, args: RequisitesInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    try:
        profile, ev_p = await ctx.gw.tracked("get_profile")
        accounts, ev_a = await ctx.gw.tracked("list_accounts")
    except BankError as err:
        from apps.agent.tools.wave2.common import bank_error_result

        return bank_error_result(err)
    accounts = [a for a in accounts if a.status != "closed" and a.kind != "deposit"]
    if args.currency:
        accounts = [a for a in accounts if a.currency.value == args.currency]
    table: list[str] = []
    f_name = ctx.facts.text(texts.label("own_name"), profile.name, step=ctx.step_id, event=ev_p)
    f_unp = ctx.facts.text(texts.label("unp"), profile.unp, step=ctx.step_id, event=ev_p)
    table += [f_name.id, f_unp.id]
    lines = [texts.t("step_results.requisites_head", name=profile.name, unp=profile.unp)]
    rows = []
    for a in accounts:
        f = ctx.facts.text(texts.label("own_iban", account=a.title), a.iban, step=ctx.step_id, event=ev_a)
        table.append(f.id)
        rows.append({"account": a.title, "currency": a.currency.value})
    main = next((a for a in accounts if a.is_default), accounts[0] if accounts else None)
    if main is not None:
        lines.append(
            texts.t("step_results.requisites_iban", account=main.title, iban=main.iban, bank=ctx.settings.bank_name)
        )
    result.summary_lines = lines
    result.view = ResponseView(table_fact_ids=table)
    result.brief = texts.t("operations.get_my_requisites.brief")
    # IBAN и имя в модель не уходят: она видит только, что реквизиты показаны (обезличивание, docs/03, принцип 6)
    result.data_for_model = {"shown": True, "accounts": rows}
    return result


REQUISITES_OPERATION = Operation(
    name="get_my_requisites",
    catalog_no=47,
    risk=RiskClass.READ,
    input_model=RequisitesInput,
    handler=get_my_requisites,
    description_for_model=(
        "Мои реквизиты для счёта или договора: наименование ИП, УНП, номера счетов (IBAN) и банк. Вызывай на "
        "«мои реквизиты», «скинь реквизиты моего счёта», «какой у меня IBAN», «мой УНП»."
    ),
    section="accounts",
    example="Мои реквизиты",
)

"""Операция 28: овердрафт и кредит (DRAFT). Условия — из предложений банка (READ-часть); заявка — документ
`request`, денег не двигает, подтверждается кнопкой. Заявку готовим, только если человек попросил."""

# ruff: noqa: E501  — строки ответа и предложения длинными строками

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    bank_error_result,
    create_document_once,
    document_result,
    money,
    not_found,
    wlabel,
    wt,
)
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.operations import RiskClass


class CreditRequestInput(OpInput):
    kind: Literal["overdraft", "credit"] = Field(default="overdraft", description="overdraft или credit")
    submit: bool = Field(default=False, description="true — человек просит подать заявку; иначе только условия")
    comment: str | None = Field(default=None, max_length=300, description="Цель кредита, если названа")
    amount: Decimal | None = Field(default=None, gt=0, description="Сумма кредита, если названа: по ней выбирается предложение")


async def create_credit_request(ctx: OpContext, args: CreditRequestInput) -> OpResult:
    result = OpResult(summary_key="answer")
    offers, ev = await ctx.gw.tracked("list_credit_offers")
    kind = args.kind
    said = ctx.session.message.lower()
    if kind == "overdraft" and re.search(r"кредит|займ|крэдыт", said) and not re.search(r"овердрафт|авердрафт|оверадрафт", said):
        kind = "credit"  # «хочу кредит», «какие у вас кредиты» — кредиты, а не овердрафт
    same = [o for o in offers if o.kind == kind]
    amount = args.amount or _amount_in(said)
    fits = [o for o in same if amount is not None and (o.min_amount or 0) <= amount <= o.limit]
    offer = min(fits, key=lambda o: o.rate_percent) if fits else (same[0] if same else None)
    if offer is None:
        return not_found("credit_offer")
    step = ctx.step_id
    ordered = re.search(r"заявк|оформ|пода[йт]|хочу\s+(взять|оформить|получить)", said)
    if kind == "credit" and len(same) > 1 and not (ordered and fits):
        # несколько кредитов: все строками — чем больше сумма, тем ниже ставка; под названную сумму — подходящий
        for o in sorted(same, key=lambda o: o.min_amount or 0):
            f_min = ctx.facts.money(wlabel("credit_min"), o.min_amount or Decimal(0), o.currency, step=step, event=ev)
            f_lim = ctx.facts.money(wlabel("credit_limit"), o.limit, o.currency, step=step, event=ev)
            f_rate = ctx.facts.text(wlabel("credit_rate"), str(o.rate_percent).replace(".", ","), step=step, event=ev, raw=str(o.rate_percent))
            result.fact_ids += [f_min.id, f_lim.id, f_rate.id]
            result.summary_lines.append(wt("steps.credit_tier", offer=o.title, min=money(o.min_amount or Decimal(0), o.currency),
                                           limit=money(o.limit, o.currency), rate=str(o.rate_percent).replace(".", ","),
                                           term=str(o.term_months or ""), conditions=o.conditions))  # fmt: skip
        if amount is not None and fits:
            f_amt = ctx.facts.money(wlabel("credit_amount"), amount, offer.currency, step=step, event=None, source="user")
            result.fact_ids.append(f_amt.id)
            head = wt("briefs.credit_fit", amount=money(amount, offer.currency), offer=offer.title, rate=str(offer.rate_percent).replace(".", ","))
        elif amount is not None:
            f_amt = ctx.facts.money(wlabel("credit_amount"), amount, offer.currency, step=step, event=None, source="user")
            result.fact_ids.append(f_amt.id)
            head = wt("briefs.credit_none", amount=money(amount, offer.currency))
        else:
            head = wt("briefs.credit_tiers")
        result.brief = head
        result.summary_lines.insert(0, head)
        result.summary_lines.append(wt("steps.credit_how"))
        result.data_for_model = {"offers": [{"id": o.id, "min": f"{o.min_amount or 0:.2f}", "limit": f"{o.limit:.2f}", "rate": str(o.rate_percent)} for o in same]}
        return result
    f_lim = ctx.facts.money(wlabel("credit_limit"), offer.limit, offer.currency, step=step, event=ev)
    f_rate = ctx.facts.text(wlabel("credit_rate"), str(offer.rate_percent).replace(".", ","), step=step, event=ev,
                            raw=str(offer.rate_percent))  # fmt: skip
    result.fact_ids += [f_lim.id, f_rate.id]
    rate = f"{str(offer.rate_percent).replace('.', ',')} %"
    result.summary_lines.append(
        wt(
            "steps.credit_offer",
            offer=offer.title,
            limit=money(offer.limit, offer.currency),
            rate=str(offer.rate_percent).replace(".", ","),
            conditions=offer.conditions,
        )
    )
    # Заявку подаём только по словам человека: вопрос «какой овердрафт мне доступен?» — это чтение условий,
    # даже если модель передала submit=true (шлюз Р-19 пускает операцию и на вопрос об условиях).
    asked = re.search(r"заявк|оформ|пода[йт]|хочу\s+(взять|оформить|получить)", ctx.session.message.lower())
    if not (args.submit or (ordered and fits and kind == "credit")) or not asked:
        key = "operations.create_credit_request.brief" if kind == "overdraft" else "briefs.credit_offer_credit"
        result.brief = wt(key, limit=money(offer.limit, offer.currency), rate=rate)
        result.summary_lines.insert(0, result.brief)
        result.data_for_model = {"offer_id": offer.id, "kind": offer.kind, "limit": f"{offer.limit:.2f}"}
        return result
    details = {"kind": kind, "offer_id": offer.id}
    comment = " ".join(x for x in (args.comment, f"Сумма кредита: {money(amount, offer.currency)}." if amount is not None else "") if x)
    if comment:
        details["comment"] = comment[:300]
    try:
        doc = await create_document_once(
            ctx, "create_credit_request", DocumentDraftInput(type="request", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    return document_result(ctx, result, doc, wt("briefs.credit_request", offer=offer.title))


def _amount_in(low: str) -> Decimal | None:
    """Сумма кредита словами человека: «кредит на 20 000», «20000 рублей в кредит»."""
    m = re.search(r"(\d[\d\s]{0,9}\d|\d)(?:[.,](\d{1,2}))?\s*(тыс\w*|к\b)?", low)
    if m is None:
        return None
    value = Decimal(re.sub(r"\s", "", m.group(1)) + (f".{m.group(2)}" if m.group(2) else ""))
    if m.group(3):
        value *= 1000
    return value if value >= 100 else None


OPERATION = Operation(
    name="create_credit_request",
    catalog_no=28,
    risk=RiskClass.DRAFT,
    input_model=CreditRequestInput,
    handler=create_credit_request,
    description_for_model=(
        "Условия овердрафта или кредита от банка; заявку (submit=true) — только если человек прямо попросил её "
        "подать. Заявка подтверждается кнопкой и денег не двигает. «Какой овердрафт мне доступен?»"
    ),
    section="products",
    wave=2,
    example="Какой овердрафт мне доступен?",
    intent=(
        r"(заявк\w*|оформи|хочу|подай)\s+.{0,30}(овердрафт|кредит)|(какой|дадут|доступен|можно\s+ли|услови"
        r"я|какие|каких|покажи|предложени\w*)\s+.{0,30}(овердрафт|оверадрафт|кредит)|(овердрафт|оверадрафт)\w*\s+.{0,20}(доступ|дадут|можн)"
        r"|(нужен|нужно|надо|взять|получить|дайте|дадите|трэба|патрэбен|патрэбны|хачу)\s+(?:\S+\s+){0,3}?(кредит|крэдыт|займ|овердрафт|авердрафт|оверадрафт)(?!\w*\s+(?:погас|закр))"
    ),
)

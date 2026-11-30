"""Операция 28: овердрафт и кредит (DRAFT). Условия — из предложений банка (READ-часть); заявка — документ
`request`, денег не двигает, подтверждается кнопкой. Заявку готовим, только если человек попросил."""

from __future__ import annotations

import re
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


async def create_credit_request(ctx: OpContext, args: CreditRequestInput) -> OpResult:
    result = OpResult(summary_key="answer")
    offers, ev = await ctx.gw.tracked("list_credit_offers")
    offer = next((o for o in offers if o.kind == args.kind), None)
    if offer is None:
        return not_found("credit_offer")
    step = ctx.step_id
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
    if not args.submit or not asked:
        key = "operations.create_credit_request.brief" if args.kind == "overdraft" else "briefs.credit_offer_credit"
        result.brief = wt(key, limit=money(offer.limit, offer.currency), rate=rate)
        result.summary_lines.insert(0, result.brief)
        result.data_for_model = {"offer_id": offer.id, "kind": offer.kind, "limit": f"{offer.limit:.2f}"}
        return result
    details = {"kind": args.kind, "offer_id": offer.id}
    if args.comment:
        details["comment"] = args.comment
    try:
        doc = await create_document_once(
            ctx, "create_credit_request", DocumentDraftInput(type="request", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    return document_result(ctx, result, doc, wt("briefs.credit_request", offer=offer.title))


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
        r"я)\s+.{0,30}(овердрафт|оверадрафт|кредит)|(овердрафт|оверадрафт)\w*\s+.{0,20}(доступ|дадут|можн)"
        r"|(нужен|нужно|надо|взять|получить|дайте|дадите|трэба|патрэбен|патрэбны|хачу)\s+(?:\S+\s+){0,3}?(кредит|крэдыт|займ|овердрафт|авердрафт|оверадрафт)(?!\w*\s+(?:погас|закр))"
    ),
)

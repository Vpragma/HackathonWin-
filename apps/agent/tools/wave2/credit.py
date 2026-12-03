"""Операция 28: овердрафт и кредит (DRAFT). Условия — из предложений банка (READ-часть); заявка — документ
`request`, денег не двигает, подтверждается кнопкой. Заявку готовим, только если человек попросил."""

# ruff: noqa: E501  — строки ответа и предложения длинными строками

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import Clarification, OpContext, OpResult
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
from apps.common.agent_response import Option
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import parse_amount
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
    named = next((o for o in same if _short(o.title) and _short(o.title) in said), None)  # «Оформи кредит «Развитие»»
    if args.comment and named is None:
        named = next((o for o in same if _short(o.title) and _short(o.title) in args.comment.lower()), None)
    chosen = ctx.session.resolved.get("offer")  # кнопка «Оформить «…»» после «на эту сумму его не оформить»
    if chosen:
        named = next((o for o in same if o.id == chosen), named)
    got = ctx.session.resolved.get("amount")  # ответ на вопрос «на какую сумму?»
    last = (getattr(ctx.session, "human_messages", None) or [""])[-1]
    if not got and last and last != ctx.session.message and re.fullmatch(r"[\d\s.,]+(?:\s*(?:byn|бун|руб\w*|р\.?|тыс\w*|к))?", last.strip().lower()):
        got = last.strip()  # голая сумма в ответ на вопрос: большие суммы ход не кладёт в «решённое» (больше остатка)
    amount = args.amount or (parse_amount(str(got)) or _amount_in(str(got).lower()) if got else None) or _amount_in(said)
    fits = [o for o in same if amount is not None and (o.min_amount or 0) <= amount <= o.limit]
    # названный кредит, если он подходит по сумме; иначе подходящий с наименьшей ставкой
    offer = named if named is not None and named in fits else min(fits, key=lambda o: o.rate_percent) if fits else (same[0] if same else None)
    if offer is None:
        return not_found("credit_offer")
    step = ctx.step_id
    words = _intent(said)
    explicit = words == "order" or bool(got)  # «оформи», «подай заявку» или ответ на «на какую сумму?»
    wants = explicit or words == "want"  # «хочу кредит», «нужен займ», «дай в долг»
    ordered = explicit
    if kind == "credit" and amount is not None and not explicit and MONTHLY_RE.search(said):
        return _monthly(ctx, result, named or offer if fits or named else None, amount, same, ev)
    if kind == "credit" and wants and amount is None:
        # сумму за человека не подставляем: спрашиваем и потом сверяем с рамками кредита
        pick = named
        lo = pick.min_amount if pick else min((o.min_amount or Decimal(0)) for o in same)
        hi = pick.limit if pick else max(o.limit for o in same)
        f_lo = ctx.facts.money(wlabel("credit_min"), lo or Decimal(0), offer.currency, step=step, event=ev)
        f_hi = ctx.facts.money(wlabel("credit_limit"), hi, offer.currency, step=step, event=ev)
        question = wt("briefs.credit_ask_named" if pick else "briefs.credit_ask", offer=pick.title if pick else "",
                      min=money(lo or Decimal(0), offer.currency), limit=money(hi, offer.currency))  # fmt: skip
        out = OpResult(status="clarification", brief=question, fact_ids=[f_lo.id, f_hi.id], clarification=Clarification(
            topic="amount", question=question, reason=texts.t("clarify.amount.why"), options=[], operation="create_credit_request"))  # fmt: skip
        return out
    if kind == "credit" and named is not None and amount is not None and not ((named.min_amount or 0) <= amount <= named.limit):
        # названный кредит на эту сумму не дают: говорим рамки и что подходит, заявку не готовим
        f_amt = ctx.facts.money(wlabel("credit_amount"), amount, named.currency, step=step, event=None, source="user")
        f_lo = ctx.facts.money(wlabel("credit_min"), named.min_amount or Decimal(0), named.currency, step=step, event=ev)
        f_hi = ctx.facts.money(wlabel("credit_limit"), named.limit, named.currency, step=step, event=ev)
        result.fact_ids += [f_amt.id, f_lo.id, f_hi.id]
        line = wt("briefs.credit_out", offer=named.title, amount=money(amount, named.currency),
                  min=money(named.min_amount or Decimal(0), named.currency), limit=money(named.limit, named.currency))  # fmt: skip
        options: list[Option] = []
        if fits:
            f_rate = ctx.facts.text(wlabel("credit_rate"), str(offer.rate_percent).replace(".", ","), step=step, event=ev, raw=str(offer.rate_percent))
            result.fact_ids.append(f_rate.id)
            line += " " + wt("briefs.credit_instead", offer=offer.title, rate=str(offer.rate_percent).replace(".", ","))
            options.append(Option(id="o1", label=wt("briefs.credit_take", offer=offer.title),
                                  payload={"offer": offer.id, "amount": f"{amount:.2f}"}))  # fmt: skip
        else:
            line += " " + wt("briefs.credit_other_amount")
        # разговор о кредите не кончается: следующая сумма («2000») — ответ на этот вопрос, а не «сумма, УНП или номер?»
        return OpResult(status="clarification", brief=line, fact_ids=result.fact_ids, clarification=Clarification(
            topic="amount", question=line, reason=texts.t("clarify.amount.why"), options=options, operation="create_credit_request"))  # fmt: skip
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
    asked = explicit or (args.submit and words != "no")
    if not (asked and (fits or kind == "overdraft")):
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


MONTHLY_RE = re.compile(r"в\s+месяц|ежемесячн\w*|плат[её]ж\w*|переплат\w*|переплач\w*|сколько\s+(?:я\s+)?(?:буду\s+)?(?:платить|отдавать)")


def _intent(said: str) -> str:
    """Что человек просит о кредите: «no» — отказался, «order» — оформить, «want» — хочет кредит, «ask» — спрашивает."""
    if re.search(r"(?<![а-я])не\s+(?:оформля\w*|оформ\w*|подава\w*|подавай|готов\w*|надо|нужно)|ничего\s+не\s+оформ|просто\s+расскажи", said):
        return "no"
    if re.search(r"оформ\w*|пода[йть]\w*\s+заявк|заявк\w*|возьми|подготовь", said):
        return "order"
    question = "?" in said or re.search(r"(?<![а-я])(?:можно|ли|какой|какая|какие|сколько|сравни\w*|срок\w*|услови\w*|выгодн\w*)(?![а-я])", said)
    if not question and re.search(r"хочу|нужен|нужна|нужно|надо|дай(?:те)?|займ|в\s+долг|одолж\w*|занять|взять", said):
        return "want"
    return "ask"


def _monthly(ctx: OpContext, result: OpResult, offer: object, amount: Decimal, same: list, ev: str | None) -> OpResult:
    """Платёж в месяц по кредиту на сумму: аннуитет по ставке и сроку подходящего кредита (самый длинный срок)."""
    step = ctx.step_id
    f_amt = ctx.facts.money(wlabel("credit_amount"), amount, "BYN", step=step, event=None, source="user")
    result.fact_ids.append(f_amt.id)
    if offer is None:
        line = wt("briefs.credit_none", amount=money(amount, "BYN"))
        result.summary_lines, result.brief = [line, *[wt("steps.credit_tier", offer=o.title, min=money(o.min_amount or Decimal(0), o.currency),
                                                         limit=money(o.limit, o.currency), rate=str(o.rate_percent).replace(".", ","),
                                                         term=str(o.term_months or ""), conditions=o.conditions) for o in same]], line  # fmt: skip
        for o in same:
            result.fact_ids += [ctx.facts.money(wlabel("credit_min"), o.min_amount or Decimal(0), o.currency, step=step, event=ev).id,
                                ctx.facts.money(wlabel("credit_limit"), o.limit, o.currency, step=step, event=ev).id,
                                ctx.facts.text(wlabel("credit_rate"), str(o.rate_percent).replace(".", ","), step=step, event=ev, raw=str(o.rate_percent)).id]  # fmt: skip
        return result
    o = offer
    n = int(o.term_months or 12)  # type: ignore[attr-defined]
    r = Decimal(str(o.rate_percent)) / Decimal(1200)  # type: ignore[attr-defined]
    pay = (amount * r / (1 - (1 + r) ** -n)).quantize(Decimal("0.01")) if r else (amount / n).quantize(Decimal("0.01"))
    over = (pay * n - amount).quantize(Decimal("0.01"))
    f_rate = ctx.facts.text(wlabel("credit_rate"), str(o.rate_percent).replace(".", ","), step=step, event=ev, raw=str(o.rate_percent))  # type: ignore[attr-defined]
    f_term = ctx.facts.count(wlabel("credit_term"), n, step=step, event=ev)
    f_pay = ctx.facts.money(wlabel("credit_monthly"), pay, "BYN", step=step, event=None, source="calc", derived_from=[f_amt.id, f_rate.id, f_term.id],
                            formula=f"аннуитет: {f_amt.id} × (ставка {f_rate.id} % / 12) ÷ (1 − (1 + ставка/12)^−{f_term.id})")  # fmt: skip
    f_over = ctx.facts.money(wlabel("credit_overpay"), over, "BYN", step=step, event=None, source="calc", derived_from=[f_pay.id, f_term.id, f_amt.id],
                             formula=f"{f_pay.id} × {f_term.id} − {f_amt.id}")  # fmt: skip
    result.fact_ids += [f_rate.id, f_term.id, f_pay.id, f_over.id]
    line = wt("briefs.credit_monthly", amount=money(amount, "BYN"), offer=o.title, rate=str(o.rate_percent).replace(".", ","),  # type: ignore[attr-defined]
              term=str(n), pay=money(pay, "BYN"), over=money(over, "BYN"))  # fmt: skip
    result.summary_lines, result.brief = [line, wt("steps.credit_monthly_note")], line
    return result


def _short(title: str) -> str:
    """«Кредит «Развитие»» → «развитие»: так человек называет кредит."""
    m = re.search(r"«([^»]+)»", title)
    return m.group(1).lower() if m else ""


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

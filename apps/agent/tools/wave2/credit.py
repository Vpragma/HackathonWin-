"""Операция 28: овердрафт и кредит (DRAFT). Условия — из предложений банка (READ-часть); заявка — документ
`request`, денег не двигает, подтверждается кнопкой. Заявку готовим, только если человек попросил."""

# ruff: noqa: E501  — строки ответа и предложения длинными строками

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.core import money_words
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
    """Кредит; платёж в той же реплике («…и отправь 5000 Альфе») — строкой, что его нужно написать отдельно."""
    from apps.agent.core.tz_more import credit_and_payment

    result = await _credit_request(ctx, args)
    await _collateral_note(ctx, result)
    if credit_and_payment(ctx.session.message.lower()) is not None:
        line = texts.t("tz.card.credit_and_pay")
        if result.clarification is not None:
            result.clarification.question = f"{result.clarification.question}\n{line}"
            result.brief = result.clarification.question
        else:
            result.summary_lines.insert(1, line)  # второй строкой: в три видимые строки ответа, а не в остаток
    return result


async def _collateral_note(ctx: OpContext, result: OpResult) -> None:
    """«Без залога на 100 000»: без залога столько не дают — говорим об этом второй строкой, а не молча «Развитие»."""
    said = ctx.session.message.lower()
    amount = _amount_in(said)
    if amount is None or not re.search(r"без\s+залог", said) or not hasattr(ctx.gw, "list_credit_offers"):
        return
    try:
        offers = [o for o in await ctx.gw.list_credit_offers() if o.kind == "credit"]
    except BankError:
        return
    free = [o for o in offers if "без залога" in (o.conditions or "").lower()]
    if not free or amount <= max(o.limit for o in free):
        return
    top = max(free, key=lambda o: o.limit)
    result.fact_ids.append(ctx.facts.money(wlabel("credit_limit"), top.limit, top.currency, step=ctx.step_id, event=None).id)
    line = wt("briefs.credit_needs_collateral", limit=money(top.limit, top.currency), offer=top.title)
    if result.clarification is not None:
        result.clarification.question = f"{result.clarification.question}\n{line}"
    else:
        result.summary_lines.insert(1, line)


async def _credit_request(ctx: OpContext, args: CreditRequestInput) -> OpResult:
    result = OpResult(summary_key="answer")
    offers, ev = await ctx.gw.tracked("list_credit_offers")
    kind = args.kind
    said = ctx.session.message.lower()
    from apps.agent.core.tz_more import credit_part

    said = credit_part(said)  # «оформи кредит на 20000 и отправь 5000 Альфе» — сумма кредита из первой части
    if kind == "overdraft" and re.search(r"кредит|займ|крэдыт", said) and not re.search(r"овердрафт|авердрафт|оверадрафт", said):
        kind = "credit"  # «хочу кредит», «какие у вас кредиты» — кредиты, а не овердрафт
    same = [o for o in offers if o.kind == kind]
    raw = credit_part_raw(ctx.session.message)
    named = next((o for o in same if _mentions(raw, o)), None)  # «Оформи кредит «Развитие»», но не «с моими оборотами»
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
    if amount is None and not got and FOLLOW_UP_RE.search(said):
        amount = await _prev_amount(ctx)  # «а сколько в месяц?», «оформи второй» после «кредит на 20 000» — та же сумма
    if named is None and (ordinal := ORDINAL_RE.search(said)) is not None and len(same) > 1:
        ranked = sorted(same, key=lambda o: o.min_amount or 0)  # «оформи второй» — второй строкой списка
        idx = {"перв": 0, "втор": 1, "трет": 2}[ordinal.group(1)]
        named = ranked[idx] if idx < len(ranked) else None
    if kind == "credit" and same and (NEG_RE.search(said) or (amount is not None and amount <= 0)):
        return _ask_amount(ctx, same, ev, "briefs.credit_bad_amount", None)
    if not _intent(said) == "order" and (LACK_RE.search(said) or (re.search(r"овердрафт", said) and re.search(r"кредит", said))):
        return _two_ways(ctx, result, offers, amount, ev)  # «не хватает 3000 на зарплату», «что лучше: овердрафт или кредит?»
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
    if kind == "credit" and amount is not None and words != "order" and (MONTHLY_RE.search(said) or TERM_RE.search(said)) and (named is None or named in fits):
        # названный кредит на эту сумму не дают — платёж по нему не считаем: ниже рамки и что подходит
        return _monthly(ctx, result, named or offer if fits or named else None, amount, same, ev)
    if kind == "credit" and amount is None and re.search(r"доллар|usd|евро|eur|валют|российск\w*\s+рубл|ипотек", said):
        return _focused(ctx, result, _focus(said, same, None, None), ev, None, offer)  # type: ignore[arg-type]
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
            options.append(Option(id="cancel", label=texts.t("guard.no"), payload={"action": "cancel"}))  # «нет» — не оформлять
        else:
            line += " " + wt("briefs.credit_other_amount")
        # разговор о кредите не кончается: следующая сумма («2000») — ответ на этот вопрос, а не «сумма, УНП или номер?»
        return OpResult(status="clarification", brief=line, fact_ids=result.fact_ids, clarification=Clarification(
            topic="amount", question=line, reason=texts.t("clarify.amount.why"), options=options, operation="create_credit_request"))  # fmt: skip
    if kind == "credit" and amount is not None and not fits and named is None and same:
        # на эту сумму кредита нет: рамки и снова вопрос о сумме — разговор о кредите продолжается
        return _ask_amount(ctx, same, ev, "briefs.credit_none_ask", amount)
    if kind == "overdraft" and amount is not None and amount > offer.limit:
        f_amt = ctx.facts.money(wlabel("credit_amount"), amount, offer.currency, step=step, event=None, source="user")
        f_lim = ctx.facts.money(wlabel("credit_limit"), offer.limit, offer.currency, step=step, event=ev)
        result.fact_ids += [f_amt.id, f_lim.id]
        result.brief = wt("briefs.credit_overdraft_over", limit=money(offer.limit, offer.currency), amount=money(amount, offer.currency))
        result.summary_lines = [result.brief]
        return result
    if named is None and not ordered and re.search(r"ставк|процент|услови|срок|почему", said):
        named = await _prepared_offer(ctx, same)  # «а какая ставка?» сразу после заявки — о кредите этой заявки
    if not ordered and re.search(r"(?<![а-яё])где\s+(?:\S+\s+)?заявк|статус\w*\s+(?:\S+\s+){0,2}?заявк|мои\s+заявк|покажи\s+(?:\S+\s+)?заявк", said):
        return await _requests(ctx, result)
    if kind == "credit" and not ordered and re.search(r"рассматрива|рассмотр|сколько\s+(?:\S+\s+)?ждать|как\s+быстро|одобр|решени", said):
        return _focused(ctx, result, ("briefs.credit_decision", sorted(same, key=lambda o: o.min_amount or 0), {}), ev, None, offer)
    if kind == "credit" and not ordered and (picked := _focus(said, same, named, amount if fits else None)) is not None:
        return _focused(ctx, result, picked, ev, amount if fits else None, offer)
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
        result.keep_lines = len(result.summary_lines)  # «три кредита» — все три в тексте ответа, а не третий под «Подробнее»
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
    asked = explicit or (args.submit and words == "want")  # вопрос «какой овердрафт мне доступен?» — не заявка (X-H29)
    if not (asked and (fits or kind == "overdraft")):
        key = "operations.create_credit_request.brief" if kind == "overdraft" else "briefs.credit_offer_credit"
        result.brief = wt(key, limit=money(offer.limit, offer.currency), rate=rate)
        result.summary_lines.insert(0, result.brief)
        result.data_for_model = {"offer_id": offer.id, "kind": offer.kind, "limit": f"{offer.limit:.2f}"}
        return result
    details = {"kind": kind, "offer_id": offer.id}
    term = _term_in(said)
    comment = " ".join(x for x in (args.comment, f"Сумма кредита: {money(amount, offer.currency)}." if amount is not None else "",
                                   f"Срок: {term} мес." if term else "") if x)  # fmt: skip
    if comment:
        details["comment"] = comment[:300]
    try:
        doc = await create_document_once(
            ctx, "create_credit_request", DocumentDraftInput(type="request", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    return document_result(ctx, result, doc, wt("briefs.credit_request", offer=offer.title))


MONTHLY_RE = re.compile(r"[ву]\s+месяц|ежемесячн\w*|штомесяц\w*|плаціць|плациць|колькі|плат[её]ж\w*|переплат\w*|переплач\w*|сколько\s+(?:я\s+)?(?:буду\s+)?(?:платить|отдавать)")


def _intent(said: str) -> str:
    """Что человек просит о кредите: «no» — отказался, «order» — оформить, «want» — хочет кредит, «ask» — спрашивает."""
    if re.search(r"(?<![а-я])не\s+(?:оформля\w*|оформ\w*|подава\w*|подавай|готов\w*|надо|нужно)|ничего\s+не\s+оформ|просто\s+расскажи", said):
        return "no"
    if STATUS_RE.search(said) and not re.search(r"оформ\w*|пода[йть]\w*|подготовь|возьми", said):
        return "ask"  # «где моя заявка на кредит?», «сколько дней рассматривают заявку?» — вопрос, а не заявка
    if re.search(r"оформ\w*|пода[йть]\w*\s+заявк|заявк\w*|возьми|подготовь|подключ\w*", said):
        return "order"
    question = "?" in said or re.search(r"(?<![а-я])(?:можно|ли|какой|какая|какие|сколько|сравни\w*|срок\w*|услови\w*|выгодн\w*)(?![а-я])", said)
    if not question and re.search(r"хочу|хачу|нужен|нужна|нужно|надо|трэба|патрэб\w*|дай(?:те|це)?|займ|в\s+долг|одолж\w*|занять|взять", said):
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
    asked = _term_in(ctx.session.message.lower())
    capped = asked is not None and asked > n  # «Оборот на 5 лет» — его дают на 36 мес.: считаем на 36 и говорим об этом
    if asked is not None and 0 < asked < n:
        n = asked  # «на 6 месяцев», «на 2 года» — в пределах срока кредита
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
    if capped:
        result.summary_lines.insert(1, wt("briefs.credit_term_cap", offer=o.title, term=str(n)))  # type: ignore[attr-defined]
    return result


def _mentions(raw: str, o: object, *, lowered: bool = False) -> bool:
    """Кредит назван: «кредит Старт», «Оборот» с большой буквы, «Развитие» в кавычках. «С моими оборотами», «ссуда на
    развитие бизнеса» — обычные слова, а не кредит банка. `lowered` — текст уже в нижнем регистре: только «кредит X» и «X»."""
    n = _short(o.title)  # type: ignore[attr-defined]
    if not n:
        return False
    low = raw.lower()
    if re.search(r"«" + n[:5] + r"|кредит\w*\s+«?" + n[:5], low):
        return True
    if lowered:
        return bool(re.search(r"(?<![а-яё])" + n[:5] + r"\w*(?:\s+(?:и|или|от|с|со|и\s+от))\s|(?:\s(?:и|или|от|с|со))\s+" + n[:5], low))
    return bool(re.search(r"(?<![а-яёА-ЯЁ])" + n[:1].upper() + n[1:5], raw))


def credit_part_raw(message: str) -> str:
    """Часть реплики о кредите в исходном регистре (без платежа в той же реплике)."""
    from apps.agent.core.tz_more import credit_part

    part = credit_part(message.lower())
    return message[: len(part)]


def _short(title: str) -> str:
    """«Кредит «Развитие»» → «развитие»: так человек называет кредит."""
    m = re.search(r"«([^»]+)»", title)
    return m.group(1).lower() if m else ""


def _amount_in(low: str) -> Decimal | None:
    """Сумма кредита словами человека: «кредит на 20 000», «20000 рублей в кредит», «на пятьдесят тысяч». Числа срока
    и штук («на 12 месяцев», «3 кредита», «под 15 %») суммой не считаются."""
    low = re.sub(r"(?<![\d.,])(\d{1,3})[.,](\d{3})(?![\d.,])", r"\1\2", low)  # «20.000», «20,000» — двадцать тысяч
    for m in re.finditer(r"(\d[\d\s]{0,9}\d|\d)(?:[.,](\d{1,2}))?\s*(тыс\w*|к\b)?", low):
        tail = low[m.end():m.end() + 12]
        if not m.group(3) and re.match(r"\s*(?:мес|год|лет|%|процент|раз|кредит|штук|заявк|дн)", tail):
            continue
        value = Decimal(re.sub(r"\s", "", m.group(1)) + (f".{m.group(2)}" if m.group(2) else ""))
        if m.group(3):
            value *= 1000
        if value >= 100:
            return value
    for found in money_words.find_amounts(low):
        if found.value >= 100:
            return found.value
    return None


async def _prepared_offer(ctx: OpContext, same: list) -> object | None:
    """Кредит заявки, подготовленной прошлым ходом."""
    for doc_id in reversed(list(getattr(ctx.session, "prepared", None) or [])):
        try:
            doc = await ctx.gw.get_document(doc_id)
        except BankError:
            continue
        offer_id = (doc.details or {}).get("offer_id")
        if doc.type == "request" and offer_id:
            return next((o for o in same if o.id == offer_id), None)
    return None


STATUS_RE = re.compile(r"(?<![а-яё])(?:где|когда|статус\w*|рассматрива\w*|рассмотр\w*|одобр\w*|сколько\s+(?:\S+\s+)?(?:дней|ждать|времени))")


async def _requests(ctx: OpContext, result: OpResult) -> OpResult:
    """«Где моя заявка на кредит?» — последние заявки и их статус из банка."""
    try:
        by_type = getattr(ctx.gw, "list_documents_by_type", None)
        docs = await by_type("request", limit=50) if by_type is not None else await ctx.gw.list_documents(limit=200)
    except BankError as err:
        return bank_error_result(err)
    mine = sorted([d for d in docs if d.type == "request" and (d.details or {}).get("kind") in ("credit", "overdraft")],
                  key=lambda d: d.created_at, reverse=True)[:3]  # fmt: skip
    if not mine:
        result.summary_lines = [wt("briefs.credit_requests_none")]
    else:
        result.summary_lines = [wt("briefs.credit_requests_head")]
        for d in mine:
            status = texts.t_or(f"doc_status.{d.status.value}.label", d.status.value)
            result.summary_lines.append(wt("briefs.credit_request_line", number=d.number, title=d.title or "", status=status))
    result.brief = result.summary_lines[0]
    return result


LACK_RE = re.compile(r"не\s+хват\w*|нехватк\w*|кассов\w*\s+разрыв")


def _two_ways(ctx: OpContext, result: OpResult, offers: list, amount: Decimal | None, ev: str | None) -> OpResult:
    """Нехватка денег: овердрафт (короткий разрыв) и подходящий кредит — две строки и как оформить."""
    step = ctx.step_id
    lines = [wt("briefs.credit_two_ways")]
    for od in [o for o in offers if o.kind == "overdraft"][:1]:
        result.fact_ids += [ctx.facts.money(wlabel("credit_limit"), od.limit, od.currency, step=step, event=ev).id,
                            ctx.facts.text(wlabel("credit_rate"), str(od.rate_percent).replace(".", ","), step=step, event=ev, raw=str(od.rate_percent)).id]  # fmt: skip
        lines.append(wt("steps.credit_offer", offer=od.title, limit=money(od.limit, od.currency), rate=str(od.rate_percent).replace(".", ","), conditions=od.conditions))
    credits = sorted([o for o in offers if o.kind == "credit"], key=lambda o: o.min_amount or 0)
    fit = next((o for o in credits if amount is not None and (o.min_amount or 0) <= amount <= o.limit), credits[0] if credits else None)
    if fit is not None:
        lines.append(_tier_facts(ctx, result, fit, ev))
    if amount is not None:
        result.fact_ids.append(ctx.facts.money(wlabel("credit_amount"), amount, "BYN", step=step, event=None, source="user").id)
    lines.append(wt("briefs.credit_two_ways_how"))
    result.summary_lines, result.brief = lines, lines[0]
    return result


NEG_RE = re.compile(r"минус\s*\d|(?<![\w\d])-\s*\d")
ORDINAL_RE = re.compile(r"(?<![а-яё])(перв|втор|трет)(?:ый|ой|ий|ого|ым|ую|ая|ое|ь\w*)(?![а-яё])")
FOLLOW_UP_RE = re.compile(r"[ву]\s+месяц|ежемесячн|переплат|переплач|оформ|сколько|ставк|процент|почему|\d+\s*(?:год|лет|мес)|на\s+(?:год|полгода)|(?<![а-яё])(?:перв|втор|трет)\w*|"
                          r"«?(?:старт|оборот|развити)")
TERM_RE = re.compile(r"(\d{1,3})\s*(?:мес|месяц)\w*|(\d{1,2})\s*(?:год\w*|лет)(?![а-яё])|(?<![а-яё])на\s+(полгода|год)(?![а-яё])")


def _term_in(low: str) -> int | None:
    """Срок словами человека: «на 6 месяцев» → 6, «на 3 года» → 36, «на полгода» → 6."""
    m = TERM_RE.search(low)
    if m is None:
        return None
    if m.group(1):
        return int(m.group(1))
    if m.group(2):
        return int(m.group(2)) * 12
    return 6 if m.group(3) == "полгода" else 12


async def _prev_amount(ctx: OpContext) -> Decimal | None:
    """Сумма из прошлых реплик разговора о кредите: «кредит на 20 000» → «а сколько в месяц?». Ответ на вопрос о сумме
    («20 тысяч») в репликах не остаётся — тогда сумма из заявки, подготовленной прошлым ходом."""
    said = list(getattr(ctx.session, "human_messages", None) or [])[:-1]
    for text in reversed(said[-3:]):
        if (found := _amount_in(text.lower())) is not None:
            return found
    for doc_id in reversed(list(getattr(ctx.session, "prepared", None) or [])):
        try:
            doc = await ctx.gw.get_document(doc_id)
        except BankError:
            continue
        comment = str((doc.details or {}).get("comment") or "")
        if doc.type == "request" and (m := re.search(r"Сумма кредита:\s*([\d\s\u00a0\u202f]+[.,]\d{2})", comment)):
            return parse_amount(m.group(1))
    return None


def _tier_facts(ctx: OpContext, result: OpResult, o: object, ev: str | None) -> str:
    step = ctx.step_id
    result.fact_ids += [
        ctx.facts.money(wlabel("credit_min"), o.min_amount or Decimal(0), o.currency, step=step, event=ev).id,  # type: ignore[attr-defined]
        ctx.facts.money(wlabel("credit_limit"), o.limit, o.currency, step=step, event=ev).id,  # type: ignore[attr-defined]
        ctx.facts.text(wlabel("credit_rate"), str(o.rate_percent).replace(".", ","), step=step, event=ev, raw=str(o.rate_percent)).id,  # type: ignore[attr-defined]
    ]
    return wt("steps.credit_tier", offer=o.title, min=money(o.min_amount or Decimal(0), o.currency), limit=money(o.limit, o.currency),  # type: ignore[attr-defined]
              rate=str(o.rate_percent).replace(".", ","), term=str(o.term_months or ""), conditions=o.conditions)  # type: ignore[attr-defined]  # fmt: skip


def _ask_amount(ctx: OpContext, same: list, ev: str | None, key: str, amount: Decimal | None) -> OpResult:
    """Сумма вне рамок или меньше нуля: рамки всех кредитов и снова вопрос о сумме (тот же разговор)."""
    step = ctx.step_id
    lo = min((o.min_amount or Decimal(0)) for o in same)
    hi = max(o.limit for o in same)
    cur = same[0].currency
    ids = [ctx.facts.money(wlabel("credit_min"), lo, cur, step=step, event=ev).id, ctx.facts.money(wlabel("credit_limit"), hi, cur, step=step, event=ev).id]
    values = {"min": money(lo, cur), "limit": money(hi, cur)}
    if amount is not None:
        ids.append(ctx.facts.money(wlabel("credit_amount"), amount, cur, step=step, event=None, source="user").id)
        values["amount"] = money(amount, cur)
    line = wt(key, **values)
    return OpResult(status="clarification", brief=line, fact_ids=ids, clarification=Clarification(
        topic="amount", question=line, reason=texts.t("clarify.amount.why"), options=[], operation="create_credit_request"))  # fmt: skip


def _focus(said: str, same: list, named: object, amount: Decimal | None) -> tuple[str, list, dict[str, str]] | None:
    """О чём именно вопрос: (ключ заголовка, какие кредиты показать, значения). None — показать все строки как раньше."""
    ranked = sorted(same, key=lambda o: o.min_amount or 0)
    mentioned = [o for o in ranked if o is named or _mentions(said, o, lowered=True)]
    if re.search(r"доллар|usd|евро|eur|валют|российск\w*\s+рубл", said):
        return "briefs.credit_byn_only", ranked, {}
    if re.search(r"ипотек", said):
        return "briefs.credit_no_mortgage", ranked, {}
    if amount is not None and not mentioned:
        return "", [], {}  # на названную сумму — подходящий кредит (заголовок соберёт _focused)
    if (pct := re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:%|процент)", said)) is not None:
        asked = Decimal(pct.group(1).replace(",", "."))
        ok = [o for o in ranked if Decimal(str(o.rate_percent)) <= asked]
        if ok:
            return "briefs.credit_rate_ok", ok, {"asked": pct.group(1)}
        best = min(ranked, key=lambda o: o.rate_percent)
        return "briefs.credit_rate_none", [best], {"asked": pct.group(1)}
    if re.search(r"дешев|дешёв|выгодн|(?:низк|меньш|минимальн)\w*\s+(?:\S+\s+)?ставк|ставк\w*\s+(?:\S+\s+)?(?:ниже|меньше|минимальн)", said):
        # «какой выгоднее на 15 000: Старт или Оборот?» — из названных и подходящих по сумме, а не самый дешёвый вообще
        pool = mentioned or ranked
        if amount is not None:
            pool = [o for o in pool if (o.min_amount or 0) <= amount <= o.limit] or pool
        return "briefs.credit_cheapest", [min(pool, key=lambda o: o.rate_percent)], {}
    if re.search(r"документ|справк|что\s+нужно\s+для|что\s+надо\s+для|какие\s+нужны|требовани", said):
        return "briefs.credit_documents", ranked, {}
    if re.search(r"уже\s+есть\s+(?:\S+\s+)?кредит|ещ[её]\s+один\s+кредит|второй\s+кредит|действующ\w*\s+кредит", said):
        return "briefs.credit_second", ranked, {}
    if re.search(r"без\s+залог", said):
        return "briefs.credit_no_collateral", [o for o in ranked if "без залога" in (o.conditions or "").lower()] or ranked, {}
    if re.search(r"залог|поручител", said):
        hit = [o for o in ranked if re.search(r"залог|поручител", (o.conditions or "").lower()) and "без залога" not in (o.conditions or "").lower()]
        return "briefs.credit_collateral", hit or ranked, {}
    if re.search(r"максимальн|самый\s+большой|самая\s+большая|наибольш|больше\s+всего|до\s+скольки|сколько\s+максимум", said):
        return "briefs.credit_biggest", [max(ranked, key=lambda o: o.limit)], {}
    if re.search(r"минимальн|самый\s+маленьк|самая\s+маленьк|от\s+скольки|меньше\s+всего", said):
        return "briefs.credit_smallest", [min(ranked, key=lambda o: o.min_amount or 0)], {}
    if len(mentioned) >= 2:
        return "briefs.credit_compare", mentioned, {}
    if len(mentioned) == 1 or named is not None:
        return "", mentioned or [named], {}
    return None


def _focused(ctx: OpContext, result: OpResult, picked: tuple[str, list, dict[str, str]], ev: str | None, amount: Decimal | None, offer: object) -> OpResult:
    """Ответ на вопрос о конкретном: заголовок, нужные строки кредитов и как оформить."""
    key, shown, values = picked
    step = ctx.step_id
    if amount is not None and not shown:
        shown = [offer]
        f_amt = ctx.facts.money(wlabel("credit_amount"), amount, offer.currency, step=step, event=None, source="user")  # type: ignore[attr-defined]
        result.fact_ids.append(f_amt.id)
        key, values = "briefs.credit_fit", {"amount": money(amount, offer.currency), "offer": offer.title,  # type: ignore[attr-defined]
                                            "rate": str(offer.rate_percent).replace(".", ",")}  # type: ignore[attr-defined]  # fmt: skip
    lines = [_tier_facts(ctx, result, o, ev) for o in shown]
    if key:
        first = shown[0]
        if "asked" in values:
            result.fact_ids.append(ctx.facts.text(wlabel("credit_rate"), values["asked"], step=step, event=None, source="user").id)
        base = {"offer": first.title, "rate": str(first.rate_percent).replace(".", ","), "min": money(first.min_amount or Decimal(0), first.currency),
                "limit": money(first.limit, first.currency)}  # fmt: skip
        head = wt(key, **{**base, **values})
        lines.insert(0, head)
    if amount is not None:
        lines.append(wt("briefs.credit_how_amount", amount=money(amount, offer.currency)))  # type: ignore[attr-defined]
    elif len(shown) == 1:
        title = shown[0].title
        lines.append(wt("briefs.credit_how_named", offer=title[:1].lower() + title[1:]))  # «оформи кредит «Старт» на …»
    else:
        lines.append(wt("steps.credit_how"))
    result.summary_lines = lines
    result.brief = lines[0]
    result.data_for_model = {"offers": [{"id": o.id, "rate": str(o.rate_percent)} for o in shown]}
    return result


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

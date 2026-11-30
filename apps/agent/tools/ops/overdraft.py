"""Операции 49 и 50: овердрафт к счёту — сколько можно занять (READ) и новый лимит (DRAFT).

Овердрафт к счёту есть не в каждом банке: умеет ли его банк, говорит переходник (`core/bank_caps.py`). Где его нет,
модели эти операции не предлагаются, а на просьбу помощник отвечает честно. Лимит, долг, ставку и наибольший лимит даёт
банк — помощник их не вычисляет. Новый лимит — документ, который подписывает человек кодом.
"""

from __future__ import annotations

import re
from decimal import Decimal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import amount_of, bank_error_result, create_document_once, document_result, money
from apps.common.agent_response import Assumption, Option, ResponseView
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.bank_caps import Overdraft
from apps.common.money import format_date, parse_amount, q
from apps.common.operations import RiskClass

# «подними на 1 000», «на тысячу меньше» — прибавка к нынешнему лимиту, а не новый лимит
MORE_RE = re.compile(r"(?<![а-я])(?:подним|увелич|добав|прибав|расшир|павялич|больше|выше)\w*")
LESS_RE = re.compile(r"(?<![а-я])(?:уменьш|сниз|убав|сократ|зменш|меньше|ниже)\w*")
BY_RE = re.compile(
    r"(?<![а-я])на\s+(?:еще\s+)?(?:\d|тысяч|тыщ|сотн|пятьсот|двест|трист|четырест|полторы|две\s|три\s|пять\s)"
)
OFF_RE = re.compile(r"(?<![а-яё])(отключ\w*|выключ\w*|убер\w*|убрать|закр(?:ой|ыть|ойте)\w*|отказ\w*|адключ\w*)")


def _percent(value: Decimal) -> str:
    return format(value.normalize(), "f").replace(".", ",")


def _step(said: str) -> int:
    """+1 — прибавить к лимиту, −1 — убавить, 0 — названа сама сумма лимита («до 5 000», «поставь 5 000»)."""
    if not BY_RE.search(said) or re.search(r"(?<![а-я])до\s+\d", said):
        return 0
    return 1 if MORE_RE.search(said) else -1 if LESS_RE.search(said) else 0


class OverdraftInput(OpInput):
    amount: str | None = Field(
        default=None, description="Сколько занять — посчитать проценты: «если взять 1000 на месяц»"
    )
    term: str | None = Field(default=None, description="На какой срок занять, словами: «на месяц», «на 10 дней»")


TERM_DAYS_RE = re.compile(r"(\d{1,3})\s*(?:дн|день|дня|сут)")
TERM_WEEKS_RE = re.compile(r"(?:(\d{1,2})\s*)?(?:недел|тыдн|тыдз)")
TERM_MONTHS_RE = re.compile(r"(?:(\d{1,2})\s*)?(?:мес|месяц)")


def term_days(text: str | None) -> int | None:
    """«на месяц» — 30 дней, «на 2 недели» — 14, «на 10 дней» — 10. Не назван — None."""
    low = (text or "").lower().replace("ё", "е")
    if m := TERM_DAYS_RE.search(low):
        return int(m.group(1))
    if m := TERM_WEEKS_RE.search(low):
        return 7 * int(m.group(1) or 1)
    if m := TERM_MONTHS_RE.search(low):
        return 30 * int(m.group(1) or 1)
    return None


def _cost(ctx: OpContext, o: Overdraft, amount: Decimal, days: int, event: str | None) -> str:
    """Проценты за срок: сумма × ставка × дни / 365. Больше, чем можно занять, — говорим об этом прямо."""
    f_sum = ctx.facts.money(texts.label("amount"), amount, o.currency, step=ctx.step_id, event=None, source="user")
    f_rate = ctx.facts.text(texts.label("overdraft_rate"), _percent(o.rate_percent), step=ctx.step_id, event=event,
                            raw=str(o.rate_percent))  # fmt: skip
    f_days = ctx.facts.count(texts.label("overdraft_days"), days, step=ctx.step_id, event=None)
    cost = q(amount * o.rate_percent * days / Decimal(36500))
    ctx.facts.money(texts.label("overdraft_cost"), cost, o.currency, step=ctx.step_id, event=None, source="calc",
                    derived_from=[f_sum.id, f_rate.id, f_days.id],
                    formula=f"{f_sum.id} × {f_rate.id} % × {f_days.id} / 365")  # fmt: skip
    key = "cost" if amount <= o.available else "cost_over"
    return texts.t(f"overdraft.{key}", amount=money(amount, o.currency), days=days, rate=_percent(o.rate_percent),
                   cost=money(cost, o.currency), left=money(o.available, o.currency))  # fmt: skip


def _facts(ctx: OpContext, o: Overdraft, event: str | None) -> list[str]:
    def put(key: str, value: Decimal) -> str:
        return ctx.facts.money(texts.label(key), value, o.currency, step=ctx.step_id, event=event).id

    ids = [put("overdraft_limit", o.limit), put("overdraft_used", o.used), put("overdraft_left", o.available)]
    ids.append(put("overdraft_max", o.max_limit))
    rate = ctx.facts.text(texts.label("overdraft_rate"), _percent(o.rate_percent), step=ctx.step_id, event=event,
                          raw=str(o.rate_percent))  # fmt: skip
    return [*ids, rate.id]


async def get_overdraft(ctx: OpContext, args: OverdraftInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    try:
        o, ev = await ctx.gw.tracked("get_overdraft")
    except BankError as err:
        return bank_error_result(err)
    table = _facts(ctx, o, ev)
    values = {"limit": money(o.limit, o.currency), "used": money(o.used, o.currency),
              "left": money(o.available, o.currency), "max": money(o.max_limit, o.currency),
              "rate": _percent(o.rate_percent)}  # fmt: skip
    if o.status == "off":
        result.summary_lines = [texts.t("overdraft.off", **values)]
    else:
        result.summary_lines = [texts.t("overdraft.state", **values)]
        if o.debt_due is not None:
            ctx.facts.date(texts.label("overdraft_due"), o.debt_due, step=ctx.step_id, event=ev)
            result.summary_lines.append(texts.t("overdraft.debt", date=format_date(o.debt_due), **values))
        else:
            result.summary_lines.append(texts.t("overdraft.rate", **values))
    asked = parse_amount(str(args.amount)) if args.amount else None
    if asked is not None and asked > 0:
        days = term_days(args.term)
        result.summary_lines.append(_cost(ctx, o, q(asked), days or 30, ev))
        if days is None:
            text = texts.t("overdraft.cost_term")
            result.assumptions.append(Assumption(kind="other", text=text))
    result.view = ResponseView(table_fact_ids=table)
    result.brief = texts.t("operations.get_overdraft.brief", limit=values["limit"])
    result.data_for_model = {"limit": f"{o.limit:.2f}", "used": f"{o.used:.2f}", "left": f"{o.available:.2f}",
                             "max": f"{o.max_limit:.2f}", "status": o.status}  # fmt: skip
    return result


OVERDRAFT_OPERATION = Operation(
    name="get_overdraft",
    catalog_no=49,
    risk=RiskClass.READ,
    input_model=OverdraftInput,
    handler=get_overdraft,
    description_for_model=(
        "Овердрафт к счёту: лимит, сколько использовано и сколько ещё можно занять, ставка. Вызывай на «сколько у меня "
        "по овердрафту», «какой у меня овердрафт», «на сколько можно уйти в минус». Новый лимит — другая операция."
    ),
    section="products",
    wave=2,
    example="Сколько у меня по овердрафту?",
)


class ChangeOverdraftInput(OpInput):
    new_limit: str | None = Field(
        default=None, description="Новый лимит, как назвал человек: «5 000». Не назван — оставь пустым"
    )
    off: bool = Field(default=False, description="true — человек просит отключить овердрафт")


async def change_overdraft(ctx: OpContext, args: ChangeOverdraftInput) -> OpResult:
    result = OpResult(keep_template=True)
    try:
        o, ev = await ctx.gw.tracked("get_overdraft")
    except BankError as err:
        return bank_error_result(err)
    _facts(ctx, o, ev)
    said = (ctx.session.message or "").lower().replace("ё", "е")
    off = args.off and bool(OFF_RE.search(said))  # «отключи» — только словами человека
    limit = Decimal("0.00") if off else amount_of(ctx, args.new_limit, operation="change_overdraft")
    if isinstance(limit, OpResult):
        return limit
    if limit is None and not off:
        # «овердрафт 6000 вместо 3000», «до 3 000, ой нет, до 4 000»: сумма названа, а в вызове её нет
        from apps.agent.core import takeback

        named = {a for a in takeback.amounts(ctx.session.message or "") if a > 0}
        limit = named.pop() if len(named) == 1 else None
    values = {"old": money(o.limit, o.currency), "max": money(o.max_limit, o.currency),
              "used": money(o.used, o.currency)}  # fmt: skip
    step = 0 if off or limit is None else _step(said)
    if step:
        by, limit = limit, o.limit + step * limit
        text = texts.t("overdraft.by", by=money(by, o.currency), old=values["old"],
                       limit=money(limit, o.currency))  # fmt: skip
        ctx.facts.money(texts.label("overdraft_by"), by, o.currency, step=ctx.step_id, event=None, source="user")
        result.summary_lines.append(text)
    if limit is None or limit < 0:
        return _ask(o, texts.t("overdraft.ask.question", **values), texts.t("overdraft.ask.why", **values))
    if limit > o.max_limit:
        return _ask(o, texts.t("overdraft.ask.too_much", **values), texts.t("overdraft.ask.why", **values))
    if limit == o.limit or limit < o.used:
        key = "overdraft.same" if limit == o.limit else "overdraft.below_used"
        result.summary_key = "answer"
        result.summary_lines = [texts.t(key, **values)]
        result.brief = result.summary_lines[0]
        return result
    ctx.facts.money(texts.label("overdraft_new"), limit, o.currency, step=ctx.step_id, event=None, source="user")
    try:
        doc = await create_document_once(
            ctx,
            "change_overdraft",
            DocumentDraftInput(type="request", details={"kind": "overdraft_change", "new_limit": f"{limit:.2f}",
                                                        "account_id": o.account_id}),
        )  # fmt: skip
    except BankError as err:
        return bank_error_result(err)
    new = money(limit, o.currency)
    brief = texts.t("overdraft.brief_off" if limit == 0 else "operations.change_overdraft.brief", limit=new, **values)
    after = "overdraft.after_off" if limit == 0 else "overdraft.after"
    result.summary_lines.append(texts.t(after, limit=new, **values))
    return document_result(ctx, result, doc, brief)


def _ask(o: Overdraft, question: str, why: str) -> OpResult:
    options = [] if o.max_limit == o.limit else [
        Option(id="o1", label=money(o.max_limit, o.currency), payload={"amount": f"{o.max_limit:.2f}"})
    ]  # fmt: skip
    options.append(Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"}))
    return OpResult(
        status="clarification",
        brief=question,
        clarification=Clarification(
            topic="amount", question=question, reason=why, options=options, operation="change_overdraft"
        ),
    )


CHANGE_OVERDRAFT_OPERATION = Operation(
    name="change_overdraft",
    catalog_no=50,
    risk=RiskClass.DRAFT,
    input_model=ChangeOverdraftInput,
    handler=change_overdraft,
    description_for_model=(
        "Черновик нового лимита овердрафта к счёту: поднять, уменьшить или отключить. Лимит бери только из слов "
        "человека. Подписывает человек. «Подними овердрафт до 5 000», «отключи овердрафт»."
    ),
    section="products",
    wave=2,
    example="Подними овердрафт до 5 000",
    intent=(
        r"(подним\w*|подня\w*|повыс\w*|увелич\w*|уменьш\w*|сниз\w*|измен\w*|поменя\w*|постав\w*|сдела\w*|расшир\w*|отключ\w*"
        r"|выключ\w*|убер\w*|убра\w*|подключ\w*|включ\w*|павялич\w*|падня\w*|збольш\w*|зменш\w*|адключ\w*|падключ\w*)"
        r"\s+(?:\S+\s+){0,3}?(лимит\w*\s+)?(овв?ердрафт|оверадрафт|ау?вердрафт|овердрайфт)"
        r"|(овв?ердрафт|оверадрафт|ау?вердрафт)\w*\s+(?:[^\s.!?]+\s+){0,6}?(до\s+\d|да\s+\d|на\s+\d|отключ|подним|подня|увелич|повыс|"
        r"уменьш|стал|падня|павялич|збольш|подключ|падключ)"
        r"|(нужен|нужна|хочу|хачу|трэба|треба|патрэбен|патрэбны)\s+(?:\S+\s+){0,3}?(овердрафт|оверадрафт|ау?вердрафт)\w*"
        r".{0,70}?(?:сумм\w*|на|до|да|в\s+размере|был|быу|стал|стау)\s+(?:\S+\s+)?\d{3}"
    ),
)

"""Операция 14: регулярный и отложенный платёж (DRAFT). Документ `payment_schedule` подтверждается кодом:
деньги потом уходят без человека. Создать или отменить расписание; сумму и получателя не угадываем."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.core import purposes
from apps.agent.core.corrections import again_purpose
from apps.agent.core.purposes import from_words as purpose_from_words
from apps.agent.tools import repeats
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bad_input,
    bank_error_result,
    clarify,
    clarify_amount,
    clarify_purpose,
    create_document_once,
    document_result,
    last_payment_in_category,
    money,
    not_found,
    payee_by_category,
    pick_account,
    resolve_counterparty,
    wt,
)
from apps.agent.tools.wave2.lists import list_schedules
from apps.common.agent_response import Check, Option
from apps.common.bank import Account, BankError, Counterparty, DocumentDraftInput
from apps.common.bank_wave2 import validate_details
from apps.common.money import Currency, format_date
from apps.common.operations import RiskClass


class SchedulePaymentInput(OpInput):
    action: Literal["create", "cancel", "list"] = Field(
        default="create", description="create — поставить, cancel — снять, list — показать действующие"
    )
    counterparty_id: str | None = Field(default=None, description="Получатель cp_… или название/метка")
    amount: str | None = Field(default=None, description="Сумма каждого платежа, как назвал человек")
    day: int | None = Field(
        default=None, ge=1, le=31, description="Каждый месяц в этот день (1–28; про 29–31 помощник переспросит)"
    )
    on: date | None = Field(default=None, description="Один раз в эту дату (отложенный платёж)")
    purpose: str | None = Field(default=None, max_length=210, description="Назначение платежа")
    schedule_id: str | None = Field(default=None, description="Для отмены: расписание sch_…")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")
    category: Literal["rent", "supplier", "other"] | None = Field(
        default=None, description="Что ставить на расписание, если получатель не назван: rent — аренда"
    )


LAST_SAFE_DAY = 28  # день, который есть в каждом месяце


def first_date(today: date, day: int) -> date:
    """Как банк: первый платёж — строго после сегодня, выходной переносится на понедельник."""
    from datetime import timedelta

    year, month = today.year, today.month
    for _ in range(3):
        when = date(year, month, day)
        while when.weekday() >= 5:
            when += timedelta(days=1)
        if when > today:
            return when
        month, year = (1, year + 1) if month == 12 else (month + 1, year)
    raise AssertionError("не нашли дату")


async def schedule_payment(ctx: OpContext, args: SchedulePaymentInput) -> OpResult:
    if args.action == "list":
        return await list_schedules(ctx)
    result = OpResult()
    if args.action == "cancel":
        schedules, ev = await ctx.gw.tracked("list_schedules", status="active")
        sch = next((s for s in schedules if s.id == args.schedule_id), None) if args.schedule_id else None
        if sch is None and args.counterparty_id:
            cp = await resolve_counterparty(ctx, args.counterparty_id, "schedule_payment")
            if isinstance(cp, OpResult):
                return cp
            found = [s for s in schedules if s.counterparty_id == cp.id]
            sch = found[0] if len(found) == 1 else None
        if sch is None:
            return not_found("schedule")
        draft = DocumentDraftInput(type="payment_schedule", details={"action": "cancel", "schedule_id": sch.id})
        try:
            doc = await create_document_once(ctx, "schedule_payment", draft)
        except BankError as err:
            return bank_error_result(err)
        return document_result(ctx, result, doc, wt("briefs.schedule_cancel", schedule=sch.title))
    cp_raw = args.counterparty_id
    sample = None
    if not cp_raw and args.category and not ctx.session.resolved.get("counterparty_id"):
        sample = await payee_by_category(ctx, args.category, None, "schedule_payment")
        if isinstance(sample, OpResult):
            return sample
        cp_raw = sample.counterparty_id if sample else None
    cp = await resolve_counterparty(ctx, cp_raw, "schedule_payment")
    if isinstance(cp, OpResult):
        return cp
    chosen_day = ctx.session.resolved.get("day")
    day = int(chosen_day) if chosen_day else args.day
    if args.on is None and day is not None and day > LAST_SAFE_DAY:
        # 29–31-го числа нет в части месяцев: спрашиваем, а не выбираем за человека
        options = [
            Option(id=f"o{n}", label=wt("clarify.schedule_day.option", day=choice), payload={"day": str(choice)})
            for n, choice in enumerate((LAST_SAFE_DAY, 1), start=1)
        ]
        return clarify("other", "schedule_day", options, "schedule_payment", day=day, last_day=LAST_SAFE_DAY)
    if sample is None and args.category:
        # получатель назван, а назначение — нет: берём его из последнего такого же платежа этому получателю
        last = await last_payment_in_category(ctx, args.category)
        sample = last if last is not None and last.counterparty_id == cp.id else None
        sample_for_amount = False
    else:
        sample_for_amount = sample is not None
    amount = amount_of(ctx, args.amount, operation="schedule_payment")
    if amount is None and sample is not None and sample_for_amount:
        amount = sample.amount  # «плати аренду 5-го» — сумма и назначение как в последнем платеже аренды
    if isinstance(amount, OpResult):
        return amount
    if amount is None:
        return clarify_amount(ctx, cp, "schedule_payment")
    purpose = purposes.guard(str(ctx.session.resolved.get("purpose") or args.purpose or ""))
    if not purpose and sample is not None:
        # у ежемесячного платежа месяца в назначении нет: «за ноябрь 2026» относилось к прошлому платежу
        purpose = (again_purpose(repeats.without_period(sample.purpose)) or sample.purpose).strip()
    if not purpose:
        # «это за интернет в мастерскую»: за что платёж, человек уже сказал
        own = purpose_from_words([m for m in (ctx.session.human_messages or [])[-3:] if m] or [ctx.session.message or ""], cp.name)
        purpose = purposes.guard(texts.t("purpose_templates.from_words", words=own)) if own else ""
    if not purpose:
        return clarify_purpose("schedule_payment")
    if args.on is None and day is None:
        return bad_input("details.rule", "required")
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "schedule_payment", result)
    if isinstance(acc, OpResult):
        return acc
    if args.on is not None:
        if args.on <= ctx.today:
            return bad_input("details.rule.on", "date_out_of_range")
        rule, first, rule_text = {"kind": "once", "on": args.on.isoformat()}, args.on, wt(
            "schedule_rules.once", date=format_date(args.on))  # fmt: skip
    else:
        assert day is not None
        rule, first = {"kind": "monthly", "day": day}, first_date(ctx.today, day)
        rule_text = wt("schedule_rules.monthly", day=day)
    details = {"action": "create", "counterparty_id": cp.id, "rule": rule, "title": f"{cp.name}: {rule_text}"[:160]}
    validate_details("payment_schedule", details)
    draft = DocumentDraftInput(type="payment_schedule", from_account_id=acc.id, amount=amount,
                               currency=Currency.BYN, purpose=ctx.labeler.unmask_text(purpose)[:210],
                               details=details)  # fmt: skip
    found = await _repeated(ctx, cp, acc, amount, draft.purpose, first)
    result.checks += found
    result.summary_lines += [c.text for c in found if c.result == "warning"]
    try:
        doc = await create_document_once(ctx, "schedule_payment", draft)
    except BankError as err:
        return bank_error_result(err, counterparty=cp.name)
    f_first = ctx.facts.date(wt("fact_labels.schedule_first"), first, step=ctx.step_id, event=None, source="calc")
    result.fact_ids.append(f_first.id)
    brief = texts.t("operations.schedule_payment.brief", amount=money(amount), counterparty=cp.name,
                    schedule=rule_text, date=format_date(first))  # fmt: skip
    return document_result(ctx, result, doc, brief)


async def _repeated(ctx: OpContext, cp: Counterparty, acc: Account, amount: Decimal, purpose: str, first: date) -> list[Check]:
    """Такой же регулярный платёж уже действует, или за этот месяц этому получателю уже заплачено."""
    out: list[Check] = []
    try:
        active, ev = await ctx.gw.tracked("list_schedules", status="active")
    except (BankError, AttributeError):  # банк без списка расписаний: сравнить не с чем
        active, ev = [], None
    same = next((s for s in active if s.counterparty_id == cp.id and s.amount == amount), None)
    if same is not None:
        rule = wt("schedule_rules.monthly", day=same.rule.day) if same.rule.kind == "monthly" else wt(
            "schedule_rules.once", date=format_date(same.rule.on))  # fmt: skip
        if same.rule.kind == "monthly":
            ctx.facts.count(wt("fact_labels.schedule_day"), same.rule.day or 0, step=ctx.step_id, event=ev)
        f = ctx.facts.money(texts.label("same_payment"), same.amount, step=ctx.step_id, event=ev)
        text = texts.t(f"checks.{repeats.CODE}.warning_schedule", schedule=f"{money(same.amount)} {rule}")
        out.append(Check(code=repeats.CODE, result="warning", text=text, fact_ids=[f.id], source="policy"))
    if first.replace(day=1) == ctx.today.replace(day=1):
        check, _ = await repeats.check(ctx, cp.id, acc.id, amount, purpose=purpose)
        out.append(check)
    return out


OPERATION = Operation(
    name="schedule_payment",
    catalog_no=14,
    risk=RiskClass.DRAFT,
    input_model=SchedulePaymentInput,
    handler=schedule_payment,
    description_for_model=(
        "Регулярный платёж (каждый месяц в день day) или отложенный (один раз в дату on), а также снять "
        "расписание (action=cancel). Подтверждает человек кодом. Вызывай на «плати аренду 5-го числа»."
    ),
    section="payments",
    wave=2,
    example="Плати аренду 5-го числа каждого месяца",
    intent=(
        r"кажд\w*\s+(месяц|недел|день|числ)|кажд\w*\s+\d{1,2}\s*-?\s*(го\s+|е\s+)?числ|ежемесячн|еженедель"
        r"н|регулярн|\d+\s*-?\s*го\s+числа|отложенн|запланируй|по расписанию|расписани|автоплат|кожн\w*\s+"
        r"(месяц|\d)"
    ),
)

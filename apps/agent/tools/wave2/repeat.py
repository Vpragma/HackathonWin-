"""Операция 13: повтор платежа и шаблоны (DRAFT). Образец — шаблон банка или последний платёж получателю
за названный период; сумму и назначение берём из образца, не придумываем. Платёж — обычное поручение кодом."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.core.corrections import without_vat_sum
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    clarify_amount,
    clarify_purpose,
    create_payment_once,
    document_result,
    last_counterparty_in_category,
    money,
    period_assumption,
    period_of,
    pick_account,
    resolve_counterparty,
    wt,
)
from apps.agent.tools.wave2.lists import list_templates
from apps.agent.tools.wave2.payments_common import after_balance, precheck_or_error
from apps.common.bank import BankError, PaymentDraftInput
from apps.common.money import Currency, format_date
from apps.common.operations import RiskClass


class RepeatPaymentInput(OpInput):
    action: Literal["create", "list"] = Field(
        default="create", description="create — повторить платёж, list — показать шаблоны платежей"
    )
    counterparty_id: str | None = Field(default=None, description="Получатель cp_… или название/метка")
    period: str | None = Field(default=None, description="Когда был образец: «в октябре», «в прошлом месяце»")
    template_id: str | None = Field(default=None, description="Шаблон tpl_…, если человек назвал шаблон")
    amount: str | None = Field(default=None, description="Другая сумма, только если человек её назвал")
    category: Literal["rent", "supplier", "salary", "tax", "fszn", "other"] | None = Field(
        default=None, description="Что повторить, если получатель не назван: rent — аренда"
    )
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")
    document_number: str | None = Field(
        default=None,
        max_length=12,
        description="Повторить документ № N (например, отклонённый): получатель, сумма и назначение — из него, "
        "счёт получателя — нынешний из справочника",
    )


async def repeat_payment(ctx: OpContext, args: RepeatPaymentInput) -> OpResult:
    if args.action == "list":
        return await list_templates(ctx)
    result = OpResult()
    step = ctx.step_id
    sample_amount = None
    sample_purpose = ""
    sample_date: date | None = None
    cp_raw = args.counterparty_id
    if args.document_number:
        number = "".join(ch for ch in args.document_number if ch.isdigit())
        docs, _ = await ctx.gw.tracked("list_documents", limit=100)
        sample = next((d for d in docs if d.number == number and d.type == "payment_order"), None)
        if sample is None or sample.payee is None:
            return bank_error_result(BankError("NOT_FOUND", details={"entity": "document"}))
        cp_raw, sample_amount = sample.payee.id, sample.amount
        sample_purpose = (sample.fields.purpose if sample.fields else "") or ""
        sample_date = sample.created_at.date()
    elif args.template_id:
        templates, ev_t = await ctx.gw.tracked("list_templates")
        tpl = next((t for t in templates if t.id == args.template_id), None)
        if tpl is None:
            return bank_error_result(BankError("NOT_FOUND", details={"entity": "template"}))
        cp_raw, sample_amount, sample_purpose = tpl.counterparty_id, tpl.amount, tpl.purpose
        ctx.facts.text(texts.label("payee"), tpl.title, step=step, event=ev_t)
    if not cp_raw and args.category and not ctx.session.resolved.get("counterparty_id"):
        cp_raw = await last_counterparty_in_category(ctx, args.category, args.period)
    cp = await resolve_counterparty(ctx, cp_raw, "repeat_payment")
    if isinstance(cp, OpResult):
        return cp
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "repeat_payment", result)
    if isinstance(acc, OpResult):
        return acc
    if args.document_number and sample_date is not None:
        # образец — названный документ (например, отклонённый): сумма и назначение из него, счёт — нынешний
        result.summary_lines.append(wt("steps.repeat_from", date=format_date(sample_date),
                                       amount=money(sample_amount), purpose=sample_purpose))  # fmt: skip
    elif not args.template_id:
        default_from = ctx.today - timedelta(days=120)
        period = period_of(ctx, args.period, None, None) if args.period else None
        a, b = (period.date_from, period.date_to) if period else (default_from, ctx.today)
        if period:
            period_assumption(result, period)
        rows, ev = await ctx.gw.tracked("list_transactions", acc.id, a, b, counterparty_id=cp.id,
                                        direction="debit", limit=200)  # fmt: skip
        rows = [t for t in rows if t.category != "bank_fee"]
        if not rows:
            place = texts.t("search_places.statement", date_from=format_date(a), date_to=format_date(b))
            return bank_error_result(BankError("NOT_FOUND", details={"entity": "transaction"}),
                                     query=cp.name, place=place)  # fmt: skip
        last = max(rows, key=lambda t: t.booked_at)
        sample_amount, sample_purpose, sample_date = last.amount, last.purpose, last.booked_at.date()
        f_from = ctx.facts.date(texts.t_or("fact_labels.template_from", "Образец — платёж от"), sample_date,
                                step=step, event=ev)  # fmt: skip
        result.fact_ids.append(f_from.id)
        result.summary_lines.append(wt("steps.repeat_from", date=format_date(sample_date),
                                       amount=money(sample_amount), purpose=sample_purpose))  # fmt: skip
    amount = amount_of(ctx, args.amount, operation="repeat_payment")
    if isinstance(amount, OpResult):
        return amount
    amount = amount or sample_amount
    if amount is None:
        return clarify_amount(ctx, cp, "repeat_payment")
    if not sample_purpose:
        return clarify_purpose("repeat_payment")
    if amount != sample_amount:
        sample_purpose = without_vat_sum(sample_purpose) or sample_purpose  # НДС прошлой суммы к новой не подходит
    draft = PaymentDraftInput(
        from_account_id=acc.id,
        counterparty_id=cp.id,
        amount=amount,
        currency=Currency.BYN,
        purpose=sample_purpose[:210],
    )
    checked = await precheck_or_error(ctx, draft, acc, cp, result)
    if isinstance(checked, OpResult):
        return checked
    pre, _ = checked
    try:
        doc = await create_payment_once(ctx, "repeat_payment", draft)
    except BankError as err:
        return bank_error_result(err, counterparty=cp.name)
    after_balance(ctx, pre, result)
    brief = texts.t("operations.repeat_payment.brief", doc_number=doc.number,
                    date=format_date(sample_date) if sample_date else "—", amount=money(amount),
                    counterparty=cp.name)  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="repeat_payment",
    catalog_no=13,
    risk=RiskClass.DRAFT,
    input_model=RepeatPaymentInput,
    handler=repeat_payment,
    description_for_model=(
        "Повторить прошлый платёж получателю (или платёж по шаблону): та же сумма и назначение, новый черновик. "
        "Деньги не уходят — подписывает человек. Вызывай на «повтори аренду как в октябре», «как в прошлый раз»."
    ),
    section="payments",
    wave=2,
    example="Повтори аренду как в октябре",
    intent=(
        r"повтори|паутары|как в прошл\w*\s+(раз|месяц)|як у |как обычно|по шаблону|шаблон"
        r"|платеж\w*\s+заново|заново\s+платеж|такой\s+же\s+платеж"
    ),
)

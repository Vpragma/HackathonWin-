"""Операция 23: выставить счёт и напомнить должнику (DRAFT, кнопкой — денег не двигает).
Сумму и описание счёта не придумываем; напоминание — по просроченным выставленным счетам из банка."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    money,
    not_found,
    resolve_counterparty,
    wt,
)
from apps.agent.tools.wave2.lists import list_issued
from apps.common.agent_response import Assumption
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import format_date
from apps.common.operations import RiskClass

DEFAULT_DUE_DAYS = 10


class IssueInvoiceInput(OpInput):
    action: Literal["issue", "remind", "list"] = Field(
        default="issue",
        description="issue — выставить счёт, remind — напомнить должникам, list — показать выставленные",
    )
    counterparty_id: str | None = Field(default=None, description="Покупатель cp_… или название/метка")
    amount: str | None = Field(default=None, description="Сумма счёта, как назвал человек")
    description: str | None = Field(default=None, max_length=300, description="За что счёт")
    due_date: date | None = Field(default=None, description="Срок оплаты; не назван — через 10 дней")


async def issue_invoice(ctx: OpContext, args: IssueInvoiceInput) -> OpResult:
    if args.action == "list":
        return await list_issued(ctx)
    result = OpResult()
    if args.action == "remind":
        invoices, ev = await ctx.gw.tracked("list_invoices", "outgoing", status="overdue")
        if args.counterparty_id:
            cp = await resolve_counterparty(ctx, args.counterparty_id, "issue_invoice")
            if isinstance(cp, OpResult):
                return cp
            invoices = [i for i in invoices if i.counterparty_id == cp.id]
        if not invoices:
            return not_found("invoice")
        details = {"kind": "invoice_reminder", "invoice_ids": [i.id for i in invoices]}
        try:
            doc = await create_document_once(ctx, "issue_invoice", DocumentDraftInput(type="request", details=details))
        except BankError as err:
            return bank_error_result(err)
        result.fact_ids.append(ctx.facts.count(wt("fact_labels.debtors_count"), len(invoices), step=ctx.step_id,
                                               event=ev).id)  # fmt: skip
        return document_result(ctx, result, doc, wt("steps.reminder_overdue", count=len(invoices)))
    cp = await resolve_counterparty(ctx, args.counterparty_id, "issue_invoice")
    if isinstance(cp, OpResult):
        return cp
    amount = amount_of(ctx, args.amount, operation="issue_invoice")
    if isinstance(amount, OpResult):
        return amount
    from apps.agent.core import purposes

    description = purposes.guard(str(ctx.session.resolved.get("description") or args.description or ""), sums=False)
    if not description:
        # «выставить счёт „Лесной поляне“ на стол»: за что, человек сказал — вопроса не будет
        # сама просьба и ответы по ней — всегда: встречные вопросы («курс доллара») не вытесняют «за услуги» из памяти
        said = [m for m in (ctx.session.human_messages or [])[-3:] if m]
        said += [m for m in (ctx.session.message or "").splitlines() if m.strip() and m not in said]
        description = next((g for g in (purposes.goods(m, cp.name) for m in reversed(said)) if g), "")
        description = purposes.guard(description or purposes.from_words(said, cp.name), sums=False)
    if amount is None:
        from apps.agent.core.intent import user_amounts

        named = {a for a in user_amounts(ctx.session.message or "") if a > 0}
        amount = named.pop() if len(named) == 1 else None
    if amount is None or not description:
        return clarify("other", "invoice_details", [], "issue_invoice")
    due = args.due_date or ctx.today + timedelta(days=DEFAULT_DUE_DAYS)
    if args.due_date is None:
        result.assumptions.append(
            Assumption(
                kind="other", text=wt("assumptions_extra.due_default", date=format_date(due), days=DEFAULT_DUE_DAYS)
            )
        )
    details = {"counterparty_id": cp.id, "description": ctx.labeler.unmask_text(description)[:300],
               "due_date": due.isoformat()}  # fmt: skip
    try:
        doc = await create_document_once(
            ctx, "issue_invoice", DocumentDraftInput(type="invoice_issue", amount=amount, details=details)
        )
    except BankError as err:
        return bank_error_result(err, counterparty=cp.name)
    brief = texts.t("operations.issue_invoice.brief", invoice_number=doc.number, counterparty=cp.name,
                    amount=money(amount), due_date=format_date(due))  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="issue_invoice",
    catalog_no=23,
    risk=RiskClass.DRAFT,
    input_model=IssueInvoiceInput,
    handler=issue_invoice,
    description_for_model=(
        "Выставить счёт покупателю (action=issue: сумма и описание — только со слов человека) или напомнить "
        "должникам по просроченным счетам (action=remind). Подтверждается кнопкой. "
        "«Выстави счёт Уютному дому на 3 000»."
    ),
    section="invoices",
    wave=2,
    example="Выставь счёт Уютному дому на 3 000",
    intent=(
        r"(выстави(?!л)|выставь|выстау(?!л))\s+.{0,20}(сч[её]т|рахунак)|напомни\s+.{0,40}(должник|долг|просроч|оплат"
        r")|напомни\s+(им|ему|ей|всем|клиент\w*|покупател\w*)(?![а-я])"
    ),
)

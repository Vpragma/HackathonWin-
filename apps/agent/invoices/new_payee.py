"""Новый получатель из файла счёта: сначала карточка получателя на подтверждение, платёж — после неё.

Реквизиты нового контрагента обычно берутся только из слов человека (Р-09): модель не может «вынуть» их из текста
счёта. Здесь их достаёт код из файла, который человек сам приложил к своей реплике, — это его данные. Карточка
получателя всё равно ждёт подтверждения человеком; двойника известного контрагента банк пометит сам.
"""

from __future__ import annotations

from apps.agent import texts
from apps.agent.invoices.parse import InvoiceFields
from apps.agent.tools.context import OpContext, OpResult
from apps.common.agent_response import Assumption, Check
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import format_money


async def new_payee_card(ctx: OpContext, fields: InvoiceFields, checks: list[Check], note: Assumption) -> OpResult:
    from apps.agent.tools.wave2.common import bank_error_result, check, create_document_once, document_result

    name = fields.get("payee_name") or ""
    iban = (fields.get("iban") or "").replace(" ", "").upper()
    unp = fields.get("unp")
    bic = (fields.get("bic") or f"{iban[4:8]}BY2X").replace(" ", "").upper()
    kind = "individual_entrepreneur" if name.upper().startswith("ИП ") else "legal"
    details: dict = {"name": name, "iban": iban, "bic": bic, "kind": kind}
    if unp:
        details["unp"] = unp
    try:
        doc = await create_document_once(
            ctx, "create_payment_from_file", DocumentDraftInput(type="counterparty_card", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    ctx.labeler.register_counterparty(name, unp, iban)
    result = OpResult(checks=[*checks, check("new_payee", "warning")])
    if "suspicious_content" in doc.flags:
        result.checks.append(check("suspicious_content", "warning"))
    result.assumptions.append(note)
    amount = fields.amount
    result.summary_lines.append(
        texts.t(
            "invoice_file.new_payee",
            counterparty=name,
            amount=format_money(amount) if amount is not None else "—",
        )
    )
    brief = texts.t("operations.create_counterparty.brief", counterparty=name, unp=unp or "—")
    out = document_result(ctx, result, doc, brief)
    out.file_fields = sorted(n for n in fields.fields if n != "currency")
    out.uncertain_fields = list(fields.uncertain)
    return out

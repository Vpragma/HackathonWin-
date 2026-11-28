"""Операция 30: справки (DRAFT, кнопкой). Заявка на справку — документ `request`; денег не двигает."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    bank_error_result,
    create_document_once,
    document_result,
    period_assumption,
    period_of,
    pick_account,
    wt,
)
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import Currency
from apps.common.operations import RiskClass

Kind = Literal["certificate_balance", "certificate_turnover", "certificate_no_debt"]


class CertificateInput(OpInput):
    kind: Kind = Field(default="certificate_balance", description="Какая справка: об остатках, оборотах, без долгов")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный BYN")
    as_of: date | None = Field(default=None, description="На какую дату (для справки об остатках)")
    period: str | None = Field(default=None, description="Период для справки об оборотах: «за год»")


async def create_certificate_request(ctx: OpContext, args: CertificateInput) -> OpResult:
    result = OpResult()
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "create_certificate_request", result)
    if isinstance(acc, OpResult):
        return acc
    details: dict = {"kind": args.kind, "account_id": acc.id}
    if args.kind == "certificate_turnover":
        period = period_of(ctx, args.period or wt("phrases.this_year"), None, None)
        period_assumption(result, period)
        details.update({"date_from": period.date_from.isoformat(), "date_to": period.date_to.isoformat()})
    else:
        details["as_of"] = (args.as_of or ctx.today).isoformat()
    try:
        doc = await create_document_once(ctx, "create_certificate_request", DocumentDraftInput(type="request",
                                                                                               details=details))
    except BankError as err:
        return bank_error_result(err)
    brief = texts.t("operations.create_certificate_request.brief", certificate=wt(f"certificates.{args.kind}"))
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_certificate_request",
    catalog_no=30,
    risk=RiskClass.DRAFT,
    input_model=CertificateInput,
    handler=create_certificate_request,
    description_for_model=(
        "Заявка на справку банка: об остатках, об оборотах за период, об отсутствии задолженности. "
        "Подтверждается кнопкой. «Закажи справку об остатках»."
    ),
    section="service",
    wave=2,
    example="Закажи справку об остатках",
)

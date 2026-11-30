"""Операция 31: передать диалог оператору банка. В чате разговор сразу встаёт в очередь сотрудников, документа нет
(круг проверяющих 2, п. 62: «позвал — и заодно сделал заявку, которую надо подписывать»). Очереди нет (прямой вызов
чужой программы) — заявка `request` с видом `operator`, подтверждается кнопкой."""

from __future__ import annotations

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import bank_error_result, create_document_once, document_result, wt
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.operations import RiskClass


class OperatorInput(OpInput):
    comment: str | None = Field(default=None, max_length=500, description="Что передать оператору, если сказано")


async def handoff_to_operator(ctx: OpContext, args: OperatorInput) -> OpResult:
    if ctx.session.desk:
        said = wt("briefs.operator_called")
        return OpResult(summary_key="answer", brief=said, summary_lines=[said])
    details: dict = {"kind": "operator"}
    if args.comment:
        details["comment"] = ctx.labeler.mask_text(args.comment)[:500]
    try:
        doc = await create_document_once(
            ctx, "handoff_to_operator", DocumentDraftInput(type="request", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    # До подтверждения кнопкой диалог ещё не передан — так и говорим (ревизия tf530).
    return document_result(ctx, OpResult(), doc, wt("briefs.operator_ready"))


OPERATION = Operation(
    name="handoff_to_operator",
    catalog_no=31,
    risk=RiskClass.DRAFT,
    input_model=OperatorInput,
    handler=handoff_to_operator,
    description_for_model=(
        "Передать диалог живому оператору банка, когда человек просит. Подтверждается кнопкой. «Позови человека»."
    ),
    section="service",
    wave=2,
    example="Позови человека",
    intent=(
        r"оператор|позови\s+человек|паклич|чалавек|живой\s+человек|живого\s+человек|соедини\s+с|передай\s+"
        r"(диалог|разговор)|поговорить\s+с\s+(человек|оператор|сотрудник)|с\s+живым\s+человек"
        r"|свя(жи|жите|зать|заться)\s+.{0,12}с\s+(банк|оператор|человек|сотрудник|поддержк)"
    ),
)

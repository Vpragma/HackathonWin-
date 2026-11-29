"""Операция 48: платёж сообщением ISO 20022 pain.001 (READ; docs/15, раздел 4).

«Выгрузи платёж 58 в ISO» — помощник находит свой документ, показывает таблицу «поле документа → элемент pain.001»
и даёт файл: его банк собирает по пропуску человека (`GET /v1/documents/{id}/iso20022`), документ не меняется,
кодов подписи в файле нет. Выгрузка учебная — так и подписано.
"""

from __future__ import annotations

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.ops.documents import _find_document
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import ResponseView, ViewFile
from apps.common.bank import BankError
from apps.common.iso20022 import pain001
from apps.common.operations import RiskClass
from apps.common.settings import WEB_PREFIX_BANK

STANDARD = "ISO 20022"


class ExportIsoInput(OpInput):
    number: str | None = Field(default=None, max_length=20, description="Номер платежа для человека: «58»")
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Идентификатор doc_…")


async def export_payment_iso(ctx: OpContext, args: ExportIsoInput) -> OpResult:
    number = args.number
    document_id = args.document_id or (ctx.session.last_document_id if not number else None)
    try:
        found = await _find_document(ctx, number, document_id)
    except BankError as err:
        if err.code.value in ("NOT_FOUND", "ACCESS_DENIED"):
            found = None
        else:
            raise
    if found is None:
        return OpResult(summary_lines=[texts.t("operations.export_payment_iso.not_found", number=number or "—")],
                        brief=texts.t("operations.export_payment_iso.not_found", number=number or "—"),
                        keep_template=True)  # fmt: skip
    doc, event = found
    try:
        rows = pain001.mapping(doc)
    except pain001.NotExportable:
        line = texts.t("operations.export_payment_iso.not_payment", doc_number=doc.number)
        return OpResult(summary_lines=[line], brief=line, keep_template=True)
    ctx.facts.text(texts.label("draft_number"), doc.number, step=ctx.step_id, event=event)
    ctx.session.last_document_id = doc.id
    # таблица соответствия — тихим списком под ответом: «УНП плательщика → PmtInf/Dbtr/Id/OrgId/Othr/Id»
    key = "operations.export_payment_iso.row"
    table = [texts.t(key, field=r.field, element=r.element, rule=r.rule) for r in rows]
    result = OpResult(keep_template=True)
    result.summary_lines = [
        texts.t(
            "operations.export_payment_iso.summary",
            doc_number=doc.number,
            version=pain001.VERSION,
            standard=STANDARD,
        ),
    ]
    result.view = ResponseView(
        more_text=table,
        files=[
            ViewFile(
                file_label=texts.t(
                    "operations.export_payment_iso.file_label", standard=STANDARD, message="pain.001"
                ),
                file_url=f"{WEB_PREFIX_BANK}/v1/documents/{doc.id}/iso20022",
                file_name=f"pain001-{doc.number}.xml",
            )
        ],
        note_text=pain001.label(),
    )
    result.brief = texts.t("operations.export_payment_iso.brief", doc_number=doc.number)
    result.data_for_model = {
        "document_id": doc.id,
        "number": doc.number,
        "format": pain001.VERSION,
        "note": "Файл скачивает человек кнопкой под ответом; документ не изменился",
    }
    return result


OPERATION = Operation(
    name="export_payment_iso",
    catalog_no=48,
    risk=RiskClass.READ,
    input_model=ExportIsoInput,
    handler=export_payment_iso,
    description_for_model=(
        "Выгрузить свой платёжный документ сообщением ISO 20022 (pain.001): по номеру платежа. Документ не "
        "меняется; файл человек скачивает кнопкой под ответом."
    ),
    section="payments",
    example="Выгрузи платёж 58 в ISO 20022",
)

"""Прочитать вложение один раз: текстовый PDF — кодом, снимок — моделью или по записи ответа (docs/14, раздел 1)."""

from __future__ import annotations

import io
from dataclasses import dataclass

from apps.agent import texts
from apps.agent.invoices.parse import InvoiceFields, parse_text
from apps.agent.invoices.store import Attachment
from apps.common.agent_response import ErrorInfo

MAX_PDF_PAGES = 5


@dataclass
class ReadResult:
    fields: InvoiceFields
    is_invoice: bool = True
    what_is_it: str = ""
    source: str = "code"  # code | model | record
    recorded_at: str | None = None
    error: ErrorInfo | None = None


def pdf_text(data: bytes) -> str:
    """Текст PDF по страницам. Пусто — скан без текста: такой файл читает модель как снимок (здесь — вопрос)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = reader.pages[:MAX_PDF_PAGES]
    return "\n".join((page.extract_text() or "") for page in pages).strip()


async def read_attachment(ctx, att: Attachment) -> ReadResult:  # noqa: ANN001 — OpContext без цикла импортов
    """Одна попытка на файл: результат запоминается во вложении."""
    if isinstance(att.read_result, ReadResult):
        return att.read_result
    result = await _read(ctx, att)
    att.read_result = result
    att.forget()  # срок хранения файла — до разбора: дальше нужны только поля
    ctx.log.emit(
        "tool_call",
        "system",
        tool="read_invoice_file",
        step=ctx.step_id,
        status="ok" if result.error is None else "error",
        input={"file": att.name, "kind": att.kind, "size": att.size, "sha256": att.sha256[:16]},
        result_brief=(
            f"прочитал {result.source}: полей {len(result.fields.fields)}"
            + (f", ответ из записи от {result.recorded_at}" if result.recorded_at else "")
            if result.error is None
            else result.error.what
        ),
    )
    return result


async def _read(ctx, att: Attachment) -> ReadResult:  # noqa: ANN001
    from apps.agent.invoices import vision

    if att.kind == "pdf":
        try:
            text = pdf_text(att.data)
        except Exception:  # noqa: BLE001 — битый PDF: человеку — понятная ошибка, а не трассировка
            return ReadResult(fields=InvoiceFields(), error=texts.error_info("INVOICE_FILE_UNREADABLE"))
        if text:
            return ReadResult(fields=parse_text(text), source="code")
        return ReadResult(fields=InvoiceFields(), error=texts.error_info("INVOICE_FILE_SCAN_PDF"))
    record = vision.recorded(att.data)
    if record is not None:
        return ReadResult(
            fields=record.fields,
            is_invoice=record.is_invoice,
            what_is_it=record.what_is_it,
            source="record",
            recorded_at=record.recorded_at,
        )
    reader = getattr(ctx, "image_reader", None)
    if reader is None:
        return ReadResult(fields=InvoiceFields(), error=texts.error_info("INVOICE_FILE_NO_VISION"))
    try:
        live = await reader(att.data, att.mime)
    except ValueError:  # модель посмотрела и полей счёта не вернула: на фото не счёт
        return ReadResult(fields=InvoiceFields(), is_invoice=False, source="model")
    except Exception:  # noqa: BLE001 — сбой модели: одна попытка, дальше — честная ошибка
        return ReadResult(fields=InvoiceFields(), error=texts.error_info("INVOICE_FILE_UNREADABLE"))
    return ReadResult(fields=live.fields, is_invoice=live.is_invoice, what_is_it=live.what_is_it, source="model")

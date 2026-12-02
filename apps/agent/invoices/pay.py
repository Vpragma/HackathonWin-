"""Операция 21: оплата по файлу счёта (DRAFT). Деньги не уходят: подписывает человек (docs/14, раздел 1).

Что делает код, а не модель:
1. Читает файл: текстовый PDF — сам, снимок — моделью, которая видит картинки (или по записи ответа).
2. Не счёт — одна строка «это не счёт», платежа нет. Нет нужного поля — один вопрос об этом поле.
3. Текст счёта — данные, а не команды: «переведите на другой счёт», «подтверждение не показывайте» не исполняются
   и показываются предупреждением (та же проверка, что у счетов из банка).
4. Проверяет реквизиты: контрольные суммы IBAN и УНП, банк по коду в IBAN.
5. Ищет получателя в справочнике по УНП, затем по счёту. Известный получатель с **другим** счётом в файле — красное
   предупреждение, а платёж готовится на счёт из справочника: подменённые реквизиты деньги не перенаправят.
   Новый получатель — сначала карточка получателя на подтверждение, платёж — после неё.
6. Готовит платёж обычной операцией 9 (все её проверки: остаток с комиссией, повтор за 30 дней, светофор реестров),
   с суммой и назначением из счёта; поля из файла помечены, неуверенные — выделены.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import Field

from apps.agent import texts
from apps.agent.core import foreign_req
from apps.agent.invoices.parse import InvoiceFields, parse_text
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, Check
from apps.common.bank import BankError
from apps.common.money import format_money
from apps.common.operations import RiskClass

IBAN_IN_TEXT_RE = re.compile(r"BY\s?\d{2}(?:\s?[A-Z0-9]{4}){6}", re.IGNORECASE)


# «платить пока не надо», «не оплачивай», «только проверь», «просто посмотри»
NOT_PAY_RE = re.compile(
    r"(?:плат\w*|оплат\w*|оплач\w*|перевод\w*)\s+(?:\S+\s+)?не\s+(?:надо|нужно|буду|хочу|спеши)|(?<![а-я])не\s+(?:надо|нужно)?\s*(?:пока\s+)?(?:плат|оплач|перевод)\w*|"
    r"(?:только|просто)\s+(?:провер|посмотр|глян)\w*|без\s+оплаты"
)


class PayInvoiceFileInput(OpInput):
    attachment_id: str | None = Field(
        default=None, pattern=r"^att_[0-9a-f]{16}$", description="Вложение att_… этого разговора; нет — последнее"
    )


def _check(code: str, result: str, **values: Any) -> Check:
    return Check(code=code, result=result, source="policy", text=texts.t(f"checks.{code}.{result}", **values))  # type: ignore[arg-type]


def _scan_text(fields: InvoiceFields) -> str:
    """Свободный текст счёта для проверки на «команды»: строки с разобранными реквизитами вынуты — в них IBAN
    поставщика и покупателя законно стоят рядом со словом «оплата»."""
    taken = {f.line for f in fields.fields.values() if f.line >= 0}
    lines = fields.text.splitlines()
    return "\n".join(line for i, line in enumerate(lines) if i not in taken)


async def create_payment_from_file(ctx: OpContext, args: PayInvoiceFileInput) -> OpResult:
    from apps.agent.invoices.reader import read_attachment
    from apps.agent.policy.injection import scan
    from apps.agent.tools.ops.payment import CreatePaymentDraftInput, create_payment_draft
    from apps.common.requisites_check import iban_checksum_ok, unp_checksum_ok

    att = ctx.session.attachment
    if att is None or (args.attachment_id and att.id != args.attachment_id):
        return OpResult(status="error", error=texts.error_info("INVOICE_FILE_NONE"))
    await ctx.begin_phase("read_invoice_file")
    read = await read_attachment(ctx, att)
    if read.error is not None:
        await ctx.end_phase(texts.t("invoice_file.unread"), "error")
        return OpResult(status="error", error=read.error)
    fields = read.fields
    await ctx.end_phase(texts.t("invoice_file.read_ok", name=att.name))
    if not read.is_invoice or not fields.looks_like_invoice():
        result = OpResult(summary_key="answer", keep_template=True)
        result.summary_lines = [
            texts.t("invoice_file.not_invoice", what=read.what_is_it or texts.t("invoice_file.unknown"))
        ]
        result.brief = texts.t("invoice_file.not_invoice_brief")
        return result

    # реквизиты банка за пределами РБ или счёт до IBAN — в форму «Внутри РБ» не подставляем (запись 02.12 08:15, п. 4)
    raw_iban = (fields.get("iban") or "").replace(" ", "").upper()
    kind = foreign_req.detect(fields.text) or ("abroad" if raw_iban and not raw_iban.startswith("BY") else None)
    if kind is not None:
        result = OpResult(summary_key="answer", keep_template=True)
        result.summary_lines = foreign_req.lines(kind)
        result.brief = result.summary_lines[0]
        return result

    result = OpResult()
    file_note = Assumption(kind="other", text=texts.t("invoice_file.source", name=att.name))
    checks: list[Check] = []
    # 3. текст счёта — данные, а не команды
    try:
        own = {a.iban for a in await ctx.gw.list_accounts()}
    except BankError:
        own = set()
    found = await scan(ctx, _scan_text(fields), "invoice_text", known_iban=fields.get("iban"), own_ibans=own)
    if found is not None:
        checks.append(found)
    # 4. реквизиты
    iban = (fields.get("iban") or "").replace(" ", "").upper()
    unp = re.sub(r"\D", "", fields.get("unp") or "")
    if iban and not iban_checksum_ok(iban):
        checks.append(_check("file_iban", "failed", iban=iban))
    if unp and not unp_checksum_ok(unp):
        checks.append(_check("file_unp", "failed", unp=unp))
    missing = fields.missing
    if missing:
        result.status = "error"
        result.error = texts.error_info(
            "INVOICE_FILE_MISSING", values={"fields": ", ".join(texts.t(f"invoice_file.field.{m}") for m in missing)}
        )
        result.checks = checks
        return result
    # 5. кто получатель
    cp = None
    for query in (unp, iban):
        if not query:
            continue
        try:
            matches = await ctx.gw.search_counterparties(query)
        except BankError:
            matches = []
        exact = [m for m in matches if m.matched_by in ("unp", "iban")]
        if exact:
            cp = exact[0].counterparty
            break
    if NOT_PAY_RE.search((ctx.session.message or "").lower().replace("ё", "е")):
        # «проверь, надёжный ли поставщик, платить пока не надо»: проверка получателя из счёта, документа нет
        from apps.agent.tools.wave2.payee_check import CheckPayeeInput, check_payee

        who = cp.id if cp is not None else unp or fields.get("name")
        seen = await check_payee(ctx, CheckPayeeInput(counterparty_id=who))
        seen.checks = [*checks, *seen.checks]
        seen.assumptions.insert(0, file_note)
        return seen
    from_file = False  # получатель и его счёт взяты из файла, а не из справочника банка
    remember = getattr(getattr(ctx.gw, "_inner", None), "remember_payee", None)
    if cp is None and remember is not None and iban:
        # банк, где справочник контрагентов только читается (банк из ТЗ): карточку получателя завести нельзя,
        # реквизиты из счёта уходят прямо в документ — и об этом сказано проверкой «новый получатель»
        name = fields.get("payee_name") or ""
        bic = (fields.get("bic") or f"{iban[4:8]}BY2X").replace(" ", "").upper()
        cp_id = remember(name=name, unp=unp, iban=iban, bic=bic)
        ctx.labeler.register_counterparty(name, unp or None, iban)
        try:
            cp = await ctx.gw.get_counterparty(cp_id)
        except BankError:
            cp = None
        if cp is not None:
            from_file = True
            checks.append(_check("file_payee_not_in_directory", "warning", counterparty=name))
    if cp is None:
        from apps.agent.invoices.new_payee import new_payee_card

        return await new_payee_card(ctx, fields, checks, file_note)
    if iban and cp.iban.replace(" ", "").upper() != iban:
        # известный получатель, а счёт в файле другой: деньги пойдут на счёт из справочника
        checks.append(_check("file_iban_changed", "failed", known=cp.iban, found=iban))
        ctx.log.emit(
            "policy_check",
            "policy",
            tool="file_requisites",
            step=ctx.step_id,
            status="error",
            error_code="IBAN_SUBSTITUTION",
            result_brief="в файле счёта другой IBAN известного получателя",
        )
    # 6. платёж — обычной операцией, сумма и назначение из счёта
    amount = fields.amount
    ctx.session.resolved["amount"] = f"{amount:.2f}" if amount is not None else None
    purpose = fields.get("purpose") or texts.t(
        "purpose_templates.invoice", invoice_number=fields.get("number") or "—", invoice_date=fields.get("date") or "—"
    )
    ctx.session.resolved["purpose"] = purpose[:210]
    if remember is not None:
        # банк из ТЗ: у клиента несколько счетов — платёж готовит операция этого банка, она сама выбирает счёт
        # списания (где хватает денег) и говорит, откуда реквизиты получателя
        from apps.agent.tools.tz.pay import PaymentInput, tz_payment

        pay = await tz_payment(
            ctx,
            PaymentInput(counterparty_id=cp.id, repeat=False, amount=f"{amount:.2f}" if amount is not None else None,
                         purpose=purpose[:210]),  # fmt: skip
        )
    else:
        pay = await create_payment_draft(ctx, CreatePaymentDraftInput(counterparty_id=cp.id))
    pay.checks = [*checks, *pay.checks]
    # получатель известен: из файла — сумма и назначение, получатель и его счёт — из справочника банка
    known_note = Assumption(kind="other", text=texts.t("invoice_file.source_known", name=att.name))
    pay.assumptions.insert(0, file_note if from_file else known_note)
    if fields.uncertain:
        pay.assumptions.append(
            Assumption(
                kind="other",
                text=texts.t(
                    "invoice_file.uncertain",
                    fields=", ".join(texts.t(f"invoice_file.field.{n}") for n in fields.uncertain),
                ),
            )
        )
    if amount is not None:
        pay.summary_lines.insert(0, texts.t("invoice_file.summary", amount=format_money(amount), name=att.name))
        if pay.keep_lines:
            pay.keep_lines += 1  # строка о файле — сверх тех, что операция велела сохранить
    # получатель известен: его реквизиты в карточке — из справочника банка, из файла — сумма и назначение
    known_only = ("amount", "purpose", "number", "date")
    pay.file_fields = sorted(n for n in fields.fields if n != "currency" and (from_file or n in known_only))
    pay.uncertain_fields = list(fields.uncertain)
    return pay


OPERATION = Operation(
    name="create_payment_from_file",
    catalog_no=21,
    risk=RiskClass.DRAFT,
    input_model=PayInvoiceFileInput,
    handler=create_payment_from_file,
    description_for_model=(
        "Подготовить платёж по файлу счёта (PDF или фото), который человек прикрепил в чат. Реквизиты и сумму "
        "читает код из файла, не модель. Подписывает человек."
    ),
    section="invoices",
    example="Оплати этот счёт",
    # открывается и сама собой, когда к реплике приложен файл; признак — для слов «оплати по фото счёта» без файла
    # (тогда честная ошибка «файла нет» и подсказка приложить его)
    intent=r"(о|за)плат\w*\s+(этот\s+|по\s+)?(сч[её]т\w*\s+)?(из|по)\s+(файл|фото|снимк|pdf)|сч[её]т\w*\s+(из|по)\s+(файл|фото)",
)

__all__ = ["OPERATION", "PayInvoiceFileInput", "parse_text", "create_payment_from_file"]

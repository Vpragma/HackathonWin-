"""Операции 11 и 12: статус документа и причина отказа (READ), отмена неподписанного (DRAFT).

Отменить можно только `DRAFT` и `AWAITING_SIGNATURE` (Р-16). Подписанный документ из чата не отзывается:
помощник объясняет это и предлагает позвать оператора. Статус «неизвестен» помощник так и называет.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from pydantic import Field

from apps.agent import doc_words, texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.doc_number import by_number
from apps.agent.tools.ops import cancel_target
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, Option, ResponseView, ViewFile, ViewItem
from apps.common.bank import EDITABLE_STATUSES, BankError, BankErrorCode, DocStatus, Document, RejectReason
from apps.common.money import format_date, format_money
from apps.common.operations import RiskClass
from apps.common.settings import WEB_PREFIX_BANK


class GetDocumentStatusInput(OpInput):
    number: str | None = Field(default=None, max_length=20, description="Номер документа для человека: «57»")
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Идентификатор doc_…")
    counterparty_query: str | None = Field(default=None, max_length=200, description="Получатель: последний платёж ему")
    only_unsigned: bool = Field(default=False, description="Показать все неподписанные черновики")
    rejected_only: bool = Field(default=False, description="Искать отклонённый банком платёж («почему отклонили»)")
    period: str | None = Field(default=None, max_length=60, description="Когда: словами человека («вчера»)")


class CancelDocumentInput(OpInput):
    counterparty_query: str | None = Field(
        default=None, max_length=200, description="Получатель, если человек назвал его, а не номер"
    )
    number: str | None = Field(default=None, max_length=20, description="Номер черновика: «58»")
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Идентификатор doc_…")


def status_label(status: DocStatus) -> str:
    return texts.t_or(f"doc_status.{status.value}.label", status.value)


def label_of(doc: Document) -> str:
    """Статус словами; документ на паузе антимошенника — «На паузе»: подписать его пока нельзя."""
    hold = doc.fraud_hold
    if hold is not None and not hold.can_sign and doc.status in EDITABLE_STATUSES:
        return texts.t("doc_status.HOLD.label")
    return status_label(doc.status)


def _kind(doc: Document) -> str:
    """Вид документа словами: название из данных банка, а если его нет — из текстов."""
    if doc.title and any("а" <= ch <= "я" or ch == "ё" for ch in doc.title.lower()):
        return doc.title
    return texts.t_or(f"doc_kinds.{doc.type}", texts.t("doc_kinds.other"))


def _named(doc: Document) -> dict[str, str]:
    """Номер и слово для фразы об ошибке: «Заявка № 167», а не «Платёж № 167»."""
    return {"doc_number": doc.number, **doc_words.values(doc)}


def _stage(doc: Document) -> str | None:
    """Советы об отправленных деньгах и «Новый платёж» — только про платежи; у заявки и справки — свои."""
    return None if doc.type in PAYMENT_TYPES else "doc"


def doc_row(doc: Document) -> dict:
    return {
        "document_id": doc.id,
        "number": doc.number,
        "kind": doc.title or doc.type,  # «Заявка на карту» — чтобы черновик не приняли за платёж
        "status": doc.status.value,
        "status_label": status_label(doc.status),
        "amount": f"{doc.amount:.2f}" if doc.amount is not None else None,
        "amount_text": format_money(doc.amount, doc.currency) if doc.amount is not None else None,
        "counterparty": doc.payee.name if doc.payee else None,
        "created_at": doc.created_at.date().isoformat(),
        "reject_reason": doc.reject_reason.code.value if doc.reject_reason else None,
    }


# документы, которые человек назовёт «платёж»: деньги уходят со счёта
# Причина отказа словами, когда банк прислал только свой текст: текст банка — данные, человеку его не показываем, а
# узнаём по нему причину из своего списка (requisite_problems).
REJECT_WORDS: tuple[tuple[str, str], ...] = (
    (r"сч[её]т\w*[^.]{0,40}закрыт|закрыт\w*[^.]{0,40}сч[её]т", "closed_account"),
    (r"account[^.]{0,30}closed|closed[^.]{0,30}account", "closed_account"),
    (r"контрольн\w+ (?:цифр|сумм|разряд|ключ)|checksum|check digit", "checksum"),
    (r"унп", "unp_mismatch"),
    (r"бик|bic\b|swift", "unknown_bic"),
)


def reject_detail(rr: RejectReason) -> str:
    """Что именно не так: по коду причины (`details.reason`), а нет его — по словам банка. Не узнали — пусто: причина
    общими словами уже сказана, лишнего не придумываем."""
    reason = str((rr.details or {}).get("reason") or "")
    known = texts.t_or(f"requisite_problems.{reason}", "") if reason else ""
    if known or rr.code is not BankErrorCode.INVALID_REQUISITES:
        return known
    low = (rr.bank_message or "").lower()
    key = next((k for rx, k in REJECT_WORDS if re.search(rx, low)), None)
    return texts.t_or(f"requisite_problems.{key}", "") if key else ""


PAYMENT_TYPES = {"payment_order", "budget_payment", "own_transfer", "salary", "payment_batch", "loan_repayment"}


PRONOUN_REF_RE = re.compile(r"(?<![а-я])(его|ее|него|нее|этот|эту|это|тот|ту|него)(?![а-я])")


async def _dialog_document(ctx: OpContext, *, editable_only: bool) -> tuple[Document, str | None] | None:
    """Документ этого разговора, о котором говорит человек, когда номера нет: «черновик», «заявка на карту».

    В разговоре могло быть несколько документов разного вида. «Заявку» ищем среди не-платежей, «платёж» — среди
    платежей, без слова о виде — берём последний. `editable_only` — нужен тот, который ещё можно отменить; если
    такого нет, возвращаем последний подходящий: человек получит причину, почему отменить нельзя.
    """
    low = (ctx.session.message or "").lower().replace("ё", "е")
    want_payment = any(w in low for w in ("платеж", "платежк", "перевод", "поручени"))
    want_request = any(w in low for w in ("заявк", "карт", "справк", "депозит", "правил", "напоминани"))
    candidates = list(reversed(list(ctx.session.drafts)))
    last = ctx.session.last_document_id
    if last and PRONOUN_REF_RE.search(low):
        # «отмени его» сразу после «что с платежом бухгалтерам» — тот документ, о котором только что говорили,
        # а не самый новый в разговоре (haiku-3, D-64.14)
        candidates = [last, *[c for c in candidates if c != last]]
    elif last and last not in candidates:
        candidates.append(last)
    fallback: tuple[Document, str | None] | None = None
    for doc_id in candidates[:6]:
        try:
            doc, ev = await ctx.gw.tracked("get_document", doc_id)
        except BankError:
            continue
        is_payment = doc.type in PAYMENT_TYPES
        if (want_payment and not want_request and not is_payment) or (want_request and not want_payment and is_payment):
            continue
        fallback = fallback or (doc, ev)
        if not editable_only or doc.status in EDITABLE_STATUSES:
            return doc, ev
    return fallback


async def _find_document(
    ctx: OpContext, number: str | None, document_id: str | None
) -> tuple[Document, str | None] | None:
    document_id = ctx.session.resolved.get("document_id") or document_id
    if document_id:
        return await ctx.gw.tracked("get_document", document_id)
    if number:
        clean = number.strip().lstrip("№").strip()
        docs, ev = await ctx.gw.tracked("list_documents", number=clean)
        if not docs:
            # номер у этого банка с буквами («ПП-4012»), а человек назвал цифры
            docs, ev = await ctx.gw.tracked("list_documents", limit=100)
            alike = by_number(docs, clean)
            docs = [alike] if alike is not None else []
        return (docs[0], ev) if docs else None
    return None


CANCEL_AMOUNT_RE = re.compile(
    r"(?<![а-яё])(?:черновик\w*|плат[её]ж\w*|платежк\w*|документ\w*|перевод\w*)\s+(?:\w+\s+)?на\s+"
    r"(?P<amount>\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,](?P<frac>\d{1,2}))?(?![\d.,]?\d)",
    re.IGNORECASE,
)


def cancel_amount(message: str | None) -> Decimal | None:
    """«Удали черновик на 150», «отмени платёж Савицкому на 150»: сумма документа, а не его номер (корпус, H-174)."""
    m = CANCEL_AMOUNT_RE.search(message or "")
    if m is None:
        return None
    try:
        return Decimal(re.sub(r"[ \u00a0]", "", m.group("amount")) + "." + (m.group("frac") or "0"))
    except InvalidOperation:
        return None


async def _by_amount(ctx: OpContext, amount: Decimal) -> tuple[Document, str | None] | OpResult | None:
    """Неподписанный документ на эту сумму: один — он; несколько — тот, что подготовлен в этом разговоре, иначе
    вопрос с вариантами; ни одного — None."""
    docs, ev = await ctx.gw.tracked("list_documents")
    same = [d for d in docs if d.status in EDITABLE_STATUSES and d.amount is not None and d.amount == amount]
    ours = [d for d in same if d.id == ctx.session.last_document_id]
    if len(same) == 1 or ours:
        return (ours or same)[0], ev
    if not same:
        return None
    options = [
        Option(id=f"o{i}", label=f"№ {d.number} — {format_money(d.amount)}", payload={"document_id": d.id})
        for i, d in enumerate(same[:5], start=1)
    ]
    return OpResult(
        status="clarification",
        brief=texts.t("clarify.reference.question"),
        clarification=Clarification(
            topic="reference",
            question=texts.t("clarify.reference.question"),
            reason=texts.t("clarify.reference.why"),
            options=options,
            operation="cancel_document",
        ),
    )


def _not_found(query: str) -> OpResult:
    return OpResult(
        status="error",
        error=explain_bank_error(
            BankError(BankErrorCode.NOT_FOUND, details={"entity": "document"}),
            values={"query": query, "place": texts.t("search_places.documents")},
        ),
    )


def _describe(ctx: OpContext, doc: Document, ev: str | None, result: OpResult) -> None:
    for d in (doc,):
        if d.payee:
            ctx.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
    result.fact_ids.append(ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ev).id)
    result.fact_ids.append(
        ctx.facts.text(
            texts.label("doc_status"), label_of(doc), step=ctx.step_id, event=ev, raw=doc.status.value
        ).id
    )
    if doc.amount is not None:
        result.fact_ids.append(
            ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id, event=ev).id
        )
    result.fact_ids.append(
        ctx.facts.date(texts.label("doc_date"), doc.created_at.date(), step=ctx.step_id, event=ev).id
    )
    if doc.status is DocStatus.REJECTED and doc.reject_reason is not None:
        reason = texts.t_or(f"reject_reasons.{doc.reject_reason.code.value}", doc.reject_reason.code.value)
        ctx.facts.text(
            texts.label("reject_reason"), reason, step=ctx.step_id, event=ev, raw=doc.reject_reason.code.value
        )
        result.brief = texts.t("operations.get_document_status.brief_rejected", doc_number=doc.number, reason=reason)
        first = result.brief
        rr = doc.reject_reason
        detail = reject_detail(rr)
        if detail:
            # причина уже в первой строке — к ней только подробность: что именно не так (t55ce). Одна строка с
            # «Деньги не списаны.», вторая — реквизиты сейчас и следующий шаг (_rejected_next): до двух строк
            first = f"{first.rstrip('.')}: {detail.rstrip('.')}."
        result.summary_lines = [f"{first} {texts.t_or('doc_status.REJECTED.not_debited', 'Деньги не списаны.')}"]
    else:
        result.brief = texts.t(
            "operations.get_document_status.brief", doc_number=doc.number, status=label_of(doc)
        )
        hint = texts.t_or(f"doc_status.{doc.status.value}.hint", "", reason="")
        if label_of(doc) != status_label(doc.status):
            hint = texts.t("doc_status.HOLD.hint")
        elif doc.type != "payment_order":
            hint = texts.t_or(f"doc_status.{doc.status.value}.hint_doc", hint, reason="")
        key = "summary.status" if doc.type == "payment_order" else "summary.status_doc"
        words = doc_words.values(doc)
        # «Заявка на карту», а не просто «Заявка»: вид заявки человек называл сам
        words["title"] = words["doc_cap"] if doc.type == "request" else _kind(doc)
        result.summary_lines = [texts.t(key, doc_number=doc.number, status=label_of(doc), **words)]
        if hint:
            result.summary_lines.append(hint)
        if doc.status in EDITABLE_STATUSES:
            # подсказка зовёт «в карточку» — вот она: в ответе о статусе карточки нет (круг 3 проверяющих, А37)
            label = texts.t("summary.open_card", doc_number=doc.number)
            result.view = ResponseView(link_url=f"/sign?doc={doc.id}", link_label=label)
    result.data_for_model = {"document": doc_row(doc)}
    ctx.session.last_document_id = doc.id
    if doc.type == "request" and str((doc.details or {}).get("kind") or "").startswith("certificate"):
        _certificate_file(doc, result)


def _certificate_file(doc: Document, result: OpResult) -> None:
    """«И где моя справка»: исполненная — с кнопкой «Скачать справку», неисполненная — что осталось сделать."""
    if doc.status is not DocStatus.EXECUTED:
        return
    language = "en" if (doc.details or {}).get("language") == "en" else "ru"
    result.summary_lines = [
        result.summary_lines[0],
        texts.t("operations.get_document_status.certificate_ready", doc_number=doc.number),
    ]
    result.view = ResponseView(
        files=[
            ViewFile(
                file_label=texts.t("operations.get_document_status.certificate_label"),
                file_url=f"{WEB_PREFIX_BANK}/v1/documents/{doc.id}/certificate",
                file_name=f"certificate_{doc.number}_{language}.pdf",
            )
        ]
    )
    result.keep_template = True  # «скачайте кнопкой ниже» не теряется в пересказе модели


async def get_document_status(ctx: OpContext, args: GetDocumentStatusInput) -> OpResult:
    result = OpResult(summary_key="answer")
    if args.only_unsigned:
        docs = []
        ev = None
        for status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE):
            part, ev = await ctx.gw.tracked("list_documents", status=status)
            docs += part
        # как в меню банка: подписать можно готовые, документы на паузе антимошенника — отдельно и последними
        held = [d for d in docs if d.fraud_hold is not None]
        docs = [d for d in docs if d.fraud_hold is None] + held
        count = len(docs) - len(held)
        result.fact_ids.append(
            ctx.facts.count(texts.label("unsigned_count"), count, step=ctx.step_id, event=None, source="calc").id
        )
        if held:
            ctx.facts.count(texts.label("held_count"), len(held), step=ctx.step_id, event=None, source="calc")
        key = "unsigned_count" if count else "unsigned_held" if held else "unsigned_none"
        result.brief = texts.t(f"step_results.{key}", count=count, held=len(held))
        if count and held:
            result.brief += " " + texts.t("step_results.unsigned_held", held=len(held))
        lines = [result.brief]
        for d in docs:
            if d.payee:
                ctx.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
            ctx.facts.text(texts.label("doc_number"), d.number, step=ctx.step_id, event=ev)
            # сумма — та же, что в списке и в меню: вместе с комиссией, столько и спишется
            amount = d.total_debit if d.total_debit is not None else d.amount
            if amount is not None:
                ctx.facts.money(texts.label("doc_amount"), amount, d.currency, step=ctx.step_id, event=ev)
            # в строке — только то, что у документа есть: у заявки нет ни суммы, ни получателя
            what = [format_money(amount, d.currency)] if amount is not None else []
            if d.payee:
                what.append(d.payee.name)
            if not d.payee or d.amount is None:
                what.insert(0, _kind(d))
            lines.append(
                texts.t(
                    "step_results.unsigned_line",
                    doc_number=d.number,
                    what=", ".join(what),
                    status=texts.t("doc_status.HOLD.label") if d in held else status_label(d.status),
                )
            )
        result.summary_lines = lines
        result.data_for_model = {"documents": [doc_row(d) for d in docs]}
        return result

    known_number = args.number
    if args.rejected_only and not (args.number or args.document_id):
        period = resolve_period(args.period, ctx.today, default_days=30)
        docs, ev = await ctx.gw.tracked(
            "list_documents",
            status=DocStatus.REJECTED,
            date_from=period.date_from - timedelta(days=1),
            date_to=period.date_to,
            limit=20,
        )
        if not docs:
            # за названный период отказов нет — берём последний отказ за месяц и называем его дату
            docs, ev = await ctx.gw.tracked(
                "list_documents", status=DocStatus.REJECTED, date_from=ctx.today - timedelta(days=30), limit=20
            )
        if docs:
            if period.explicit:
                result.assumptions.append(
                    Assumption(
                        kind="period",
                        text=texts.t(
                            "assumptions.period",
                            phrase=period.phrase,
                            date_from=format_date(period.date_from),
                            date_to=format_date(period.date_to),
                        ),
                    )
                )
            _describe(ctx, docs[0], ev, result)
            await _rejected_next(ctx, docs[0], result)
            return result
    try:
        found = await _find_document(ctx, args.number, args.document_id)
        if found is None and args.counterparty_query:
            query = ctx.labeler.unmask_text(args.counterparty_query)
            known = ctx.session.known.get(args.counterparty_query.strip())
            if known is not None:
                cps = [known[0]]
            else:
                cps = [m.counterparty for m in await ctx.gw.search_counterparties(query) if m.score >= 0.85]
            if len(cps) != 1:
                from apps.agent.tools.ops.counterparty import named_in_message

                named = await named_in_message(ctx)
                cps = [named] if named is not None else cps
            if len(cps) == 1:
                cp = cps[0]
                ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
                # черновик этому получателю из этого же диалога — сначала он: номер известен, даже если банк молчит
                mine_here = [doc_id for doc_id, (_, cp_id) in ctx.session.drafts.items() if cp_id == cp.id]
                if mine_here:
                    known_number = ctx.session.drafts[mine_here[-1]][0]
                    found = await ctx.gw.tracked("get_document", mine_here[-1])
                else:
                    docs, ev = await ctx.gw.tracked(
                        "list_documents", date_from=ctx.today - timedelta(days=90), limit=50
                    )
                    mine = [d for d in docs if d.payee is not None and d.payee.id == cp.id]
                    if len(mine) > 1:
                        # «что с платежом Савицкому на 150»: сумма из реплики выбирает документ
                        from apps.agent.core import intent

                        said = [a for a in intent.user_amounts(ctx.session.message or "") if a > 0]
                        mine = [d for d in mine if d.amount in said] or mine
                    if mine:
                        found = (mine[0], ev)
        if found is None and not (args.number or args.document_id or args.counterparty_query):
            found = await _dialog_document(ctx, editable_only=False)
            if found is not None:
                known_number = found[0].number
    except BankError as err:
        if err.code is not BankErrorCode.STATUS_UNKNOWN:
            raise
        # «Статус сейчас неизвестен» — честно, с номером и числом попыток; об успехе не говорим
        info = explain_bank_error(err, values={"doc_number": known_number})
        return OpResult(status="error", error=info, brief=info.what)
    if found is None:
        return _not_found(args.number or args.counterparty_query or "")
    doc, ev = found
    _describe(ctx, doc, ev, result)
    await _rejected_next(ctx, doc, result)
    return result


def _spaced_iban(iban: str) -> str:
    """«BY48XPUS30120000000000000010» → «BY48 XPUS 3012 0000 0000 0000 0010»: так счёт читают и сверяют."""
    compact = (iban or "").replace(" ", "").upper()
    return " ".join(compact[i : i + 4] for i in range(0, len(compact), 4))


async def _rejected_next(ctx: OpContext, doc: Document, result: OpResult) -> None:
    """После объяснения отказа — следующий шаг (переписка человека 16:00, замечания 1–2): реквизиты получателя в
    справочнике сейчас и кнопка «Подготовить платёж заново». Итог собирает код: обещать то, чего помощник не умеет,
    модели здесь негде."""
    if doc.status is not DocStatus.REJECTED or doc.payee is None or doc.type != "payment_order":
        return
    try:
        cp = await ctx.gw.get_counterparty(doc.payee.id)
    except BankError:
        cp = None
    if cp is not None:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        ctx.facts.text(
            texts.label("payee_iban_now"), _spaced_iban(cp.iban), step=ctx.step_id, event=ctx.gw.last_event_id
        )
        changed = cp.iban.replace(" ", "").upper() != (doc.payee.iban or "").replace(" ", "").upper()
        key = "doc_status.REJECTED.iban_changed" if changed else "doc_status.REJECTED.requisites_now"
        result.summary_lines.append(
            texts.t(key, iban=_spaced_iban(cp.iban), bank=cp.bank_name or "—", unp=cp.unp or "—")
        )
    amount = format_money(doc.amount, doc.currency) if doc.amount is not None else "—"
    result.view = ResponseView(
        items=[
            ViewItem(
                key="repeat",
                title_text=texts.t("doc_status.REJECTED.next_title"),
                action_label=texts.t("doc_status.REJECTED.repeat_label", amount=amount),
                action_text=texts.t("doc_status.REJECTED.repeat_phrase", doc_number=doc.number),
            )
        ]
    )
    result.keep_template = True


async def _unsigned_for(ctx: OpContext, query: str) -> tuple[Document, str | None] | None:
    """Неподписанный черновик названному получателю: сначала из этого диалога, потом из банка."""
    name = ctx.labeler.unmask_text(query)
    known = ctx.session.known.get(query.strip())
    cps = [known[0]] if known else [m.counterparty for m in await ctx.gw.search_counterparties(name) if m.score >= 0.85]
    if len(cps) != 1:
        return None
    cp = cps[0]
    for doc_id, (_, cp_id) in reversed(list(ctx.session.drafts.items())):
        if cp_id == cp.id:
            doc, ev = await ctx.gw.tracked("get_document", doc_id)
            if doc.status in EDITABLE_STATUSES:
                return doc, ev
    docs, ev = await ctx.gw.tracked("list_documents", limit=50)
    mine = [d for d in docs if d.payee is not None and d.payee.id == cp.id and d.status in EDITABLE_STATUSES]
    return (mine[0], ev) if mine else None


async def cancel_document(ctx: OpContext, args: CancelDocumentInput) -> OpResult:
    target = await cancel_target.resolve(ctx, args)  # что отменить, решают слова человека, а не догадка модели или кода
    picked = ctx.session.resolved.get("document_id") or ctx.session.resolved.get("document_ids")
    if ctx.session.ask_cancel and not picked:
        return cancel_target.offer(ctx, target, args.number)  # вопрос или второе дело: спрашиваем, а не отменяем
    if isinstance(target, OpResult):
        return target
    if target is not None and target.many:
        return await _cancel_many(ctx, target)
    named = (target.docs[0], target.event) if target is not None and target.docs else None
    amount = cancel_amount(ctx.session.message) if not args.document_id and named is None else None
    if amount is not None and (not args.number or Decimal(re.sub(r"\D", "", args.number) or "-1") == amount):
        # «удали черновик на 150»: 150 — сумма, а не номер документа (модель могла передать её как номер)
        hit = await _by_amount(ctx, amount)
        if isinstance(hit, OpResult):
            return hit
        if hit is None:
            return OpResult(
                status="error",
                brief=texts.t("operations.cancel_document.none_for_amount", amount=format_money(amount)),
                error=explain_bank_error(
                    BankError(BankErrorCode.NOT_FOUND, details={"entity": "document"}),
                    values={"query": format_money(amount), "place": texts.t("search_places.documents")},
                ),
            )
        args = args.model_copy(update={"number": None, "document_id": hit[0].id})
    found = named or await _find_document(ctx, args.number, args.document_id)
    if found is None and args.counterparty_query:
        found = await _unsigned_for(ctx, args.counterparty_query)
    if found is None and not (args.number or args.document_id or args.counterparty_query):
        # «отмени его» — последний документ этого разговора, который ещё можно отменить
        found = await _dialog_document(ctx, editable_only=True)
    if found is None:
        if not (args.number or args.document_id):
            unsigned = [d for d in await ctx.gw.list_documents() if d.status in EDITABLE_STATUSES]
            if unsigned:
                options = [
                    Option(
                        id=f"o{i}",
                        label=f"№ {d.number}" + (f" — {format_money(d.amount)}" if d.amount is not None else ""),
                        payload={"document_id": d.id},
                    )
                    for i, d in enumerate(unsigned[:5], start=1)
                ]
                return OpResult(
                    status="clarification",
                    brief=texts.t("clarify.reference.question"),
                    clarification=Clarification(
                        topic="reference",
                        question=texts.t("clarify.reference.question"),
                        reason=texts.t("clarify.reference.why"),
                        options=options,
                        operation="cancel_document",
                    ),
                )
        return _not_found(args.number or "")
    doc, ev = found
    if doc.payee:
        ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
    if doc.id in ctx.session.cancelled:
        return _already(doc.number)
    if doc.status not in EDITABLE_STATUSES:
        err = BankError(BankErrorCode.ALREADY_PROCESSED, details={"document_id": doc.id, "status": doc.status.value})
        result = OpResult(status="error", error=explain_bank_error(err, stage=_stage(doc), values=_named(doc)))
        result.fact_ids.append(ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ev).id)
        return result
    key = ctx.idempotency_key("cancel_document", {"document_id": doc.id})
    try:
        cancelled = await ctx.gw.cancel_draft(doc.id, idempotency_key=key)
    except BankError as err:
        if err.code is BankErrorCode.ALREADY_PROCESSED:
            return OpResult(status="error", error=explain_bank_error(err, stage=_stage(doc), values=_named(doc)))
        if (err.details or {}).get("reason") == "not_this_talk":
            # документ создан не в этом разговоре: помощник его не трогает — так и сказано
            line = texts.t("summary.not_this_talk", doc_number=doc.number)
            ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ev)
            return OpResult(summary_key="answer", summary_lines=[line], keep_template=True, brief=line)
        raise
    result = OpResult(summary_key="answer")
    ev2 = ctx.gw.last_event_id
    result.fact_ids.append(ctx.facts.text(texts.label("doc_number"), cancelled.number, step=ctx.step_id, event=ev2).id)
    result.fact_ids.append(
        ctx.facts.text(
            texts.label("doc_status"),
            status_label(cancelled.status),
            step=ctx.step_id,
            event=ev2,
            raw=cancelled.status.value,
        ).id
    )
    if cancelled.amount is not None:
        ctx.facts.money(texts.label("doc_amount"), cancelled.amount, cancelled.currency, step=ctx.step_id, event=ev2)
    result.brief = texts.t("operations.cancel_document.brief", doc_number=cancelled.number)
    refused = target is not None and target.refused
    # банк без отмены (банк из ТЗ) документ только очищает: пустая запись остаётся — так и сказано, без «отменён»
    cleared = cancelled.status is not DocStatus.CANCELLED or bool(cancelled.details.get("cleared"))
    key = "summary.refused" if refused else "summary.cancelled"
    if cleared:
        key = "summary.refused_cleared" if refused else "summary.cleared"
    result.summary_lines = [texts.t(key, doc_number=cancelled.number)]
    result.data_for_model = {"document": doc_row(cancelled)}
    if cancelled.id in ctx.session.replacing:
        # прежний документ поправки: новый уже готов, речь дальше о нём
        result.summary_lines = [texts.t("again.cleared_plain" if cleared else "again.replaced_plain", number=cancelled.number)]
        ctx.session.gone.append(cancelled.number)
        return result
    ctx.session.last_document_id = cancelled.id
    ctx.session.cancelled.append(cancelled.id)
    if target is not None and target.kept:
        for d in target.kept:
            cancel_target.note(ctx.facts, d, step=ctx.step_id, event=ev2)
        rows = "; ".join(cancel_target.row(d) for d in target.kept)
        result.summary_lines.append(texts.t("clarify.cancel.kept_rows", documents=rows))
    return result


def _already(*numbers: str) -> OpResult:
    """Второй вызов об уже отменённом этим ходом: делать нечего, и ошибки нет."""
    return OpResult(brief="; ".join(texts.t("operations.cancel_document.brief", doc_number=n) for n in numbers))


async def _cancel_many(ctx: OpContext, target: cancel_target.Target) -> OpResult:
    """«отмени 176 и 177», «оба», «все»: отменяется каждый названный, о каждом сказано — отменён или нельзя и почему."""
    done: list[Document] = []
    failed: list[str] = []
    result = OpResult(summary_key="answer")
    if target.docs and all(d.id in ctx.session.cancelled for d in target.docs):
        return _already(*(d.number for d in target.docs))
    for doc in target.docs:
        if doc.id in ctx.session.cancelled:
            continue
        if doc.payee:
            ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
        why = ""
        if doc.status not in EDITABLE_STATUSES:
            why = texts.t("summary.cancel_many.done", status=status_label(doc.status).lower())
        else:
            key = ctx.idempotency_key("cancel_document", {"document_id": doc.id})
            try:
                done.append(await ctx.gw.cancel_draft(doc.id, idempotency_key=key))
                ctx.session.cancelled.append(doc.id)
            except BankError as err:
                late = err.code is BankErrorCode.ALREADY_PROCESSED
                status = status_label(DocStatus.SIGNED).lower() if late else ""
                why = texts.t("summary.cancel_many.done" if late else "summary.cancel_many.bank", status=status)
                if (err.details or {}).get("reason") == "not_this_talk":
                    why = texts.t("summary.cancel_many.not_this_talk")
        ev = ctx.gw.last_event_id
        result.fact_ids.append(ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ev).id)
        if doc.amount is not None:
            ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id, event=ev)
        if why:
            failed.append(texts.t("summary.cancel_many.failed", document=f"№ {doc.number}", why=why))
    for number in target.missing:
        ctx.facts.text(texts.label("doc_number"), number, step=ctx.step_id, event=target.event)
        failed.append(texts.t("summary.cancel_many.missing", number=number))
    lines = []
    if done:
        ctx.facts.text(texts.label("cancelled_count"), str(len(done)), step=ctx.step_id, event=ctx.gw.last_event_id)
        rows = "; ".join(cancel_target.row(d) for d in done)
        cleared = any(d.status is not DocStatus.CANCELLED or d.details.get("cleared") for d in done)
        key = "summary.cancel_many.ok_cleared" if cleared else "summary.cancel_many.ok"
        lines.append(texts.t(key, count=str(len(done)), documents=rows))
        ctx.session.last_document_id = done[-1].id
    result.summary_lines = lines + ([" ".join(failed)] if failed else [])
    result.brief = result.summary_lines[0] if result.summary_lines else ""
    result.data_for_model = {"cancelled": [doc_row(d) for d in done], "not_cancelled": failed}
    return result


STATUS_OPERATION = Operation(
    name="get_document_status",
    catalog_no=11,
    risk=RiskClass.READ,
    input_model=GetDocumentStatusInput,
    handler=get_document_status,
    description_for_model=(
        "Статус платёжного документа и причина отказа банка. Ищи по номеру, по получателю (counterparty_query) "
        "или покажи все неподписанные (only_unsigned=true)."
    ),
    section="payments",
    example="Почему отклонили вчерашний платёж?",
)

CANCEL_OPERATION = Operation(
    name="cancel_document",
    catalog_no=12,
    risk=RiskClass.DRAFT,
    input_model=CancelDocumentInput,
    handler=cancel_document,
    description_for_model=(
        "Отменить неподписанный черновик по номеру. Подписанный или исполненный документ отменить нельзя — "
        "код объяснит это человеку."
    ),
    section="payments",
    example="Отмени платёж № 57",
)

"""«Изменить» на карточке: правка именно этого документа (отчёт Б, п. 8 и 9).

Кнопка подставляет в поле «Измени платёж № 167: ». Дальше человек писал «сто двадцать» — и получал второй документ, а прежний
оставался ждать подписи; в другом банке на «60» приходил статус. Здесь: «измени … № 167» — вопрос, что изменить; любая сумма,
назначение, получатель или дата в ответе — поправка этого документа: прежний отменяется, новый готовится с тем же самым, кроме
названного. Решает код; «не надо» — документ остаётся как был.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from apps.agent import doc_words, texts
from apps.agent.core import answers, corrections, expected, intent, payees, references, takeback, undo
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.agent.tools.ops.cancel_target import row
from apps.common.bank import EDITABLE_STATUSES, BankError, Document
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

_VERB = r"(?:измени(?:те|ть)?|поменя(?:й|йте|ть)|исправ(?:ь|ьте|ить)|поправ(?:ь|ьте|ить)|отредактиру(?:й|йте)|редактировать|отредактировать|правь|правка|змяни(?:це|ць)?|выправи(?:це|ць)?|памяняй(?:це)?)"
_NUM = r"(?:№|no|номер)\s*(?P<number>\d{1,10})(?!\d)"
CHANGE_RE = re.compile(rf"^\s*(?:(?:а|ну|давай|можешь|можно|пожалуйста|теперь|слушай|хочу|надо|нужно)[\s,]+)*{_VERB}(?P<before>\s+[^№\d]{{0,60}}?)\s*{_NUM}\s*[:,;.—–-]*\s*(?P<rest>.*)$", re.DOTALL)
_LEAD = r"(?:(?:а|ну|давай|можешь|можно|пожалуйста|теперь|слушай|хочу|надо|нужно|и)[\s,]+)*"
_DOC = r"(?:платеж\w*|плацяж\w*|плацеж\w*|платежк\w*|документ\w*|дакумен\w*|инструкци\w*|черновик\w*|заявк\w*|поручени\w*|перевод\w*|перавод\w*|напоминани\w*)"
# «измени 185 на 200», «измени в платеже 999 получателя»: число сразу после «измени» или слова о документе — номер, а не сумма
BARE_CHANGE_RE = re.compile(
    rf"^\s*{_LEAD}{_VERB}\s+(?:(?:в|у|мне|мой|мою|этот|эту|этом|этой|том|той|моем|моей)\s+)*(?P<doc>{_DOC}\s+)?(?:№|no|номер)?\s*(?P<number>\d{{1,10}})(?![\d]|[.,]\d|\s*(?:руб|byn|р\.|р(?![а-я])|коп|usd|eur|долл|бакс|евро))\s*[:,;.—–-]*\s*(?P<rest>.*)$",
    re.DOTALL,
)
IN_DOC_RE = re.compile(
    rf"^\s*{_LEAD}(?:в|у|для|по)\s+(?P<doc>{_DOC})\s+(?:№|no|номер)?\s*(?P<number>\d{{1,10}})(?!\d)\s*[:,;—–-]*\s*{_VERB}\s+(?P<rest>.+)$", re.DOTALL
)
FIELD_RE = re.compile(r"(?<![а-я])(?:сумм\w*|назначени\w*|прызначэнн\w*|получател\w*|атрымальник\w*|дат[уаы]|срок\w*|день|лимит\w*)")
BARE_WHAT_RE = re.compile(r"^\s*(?:(?:на|сумм\w*|назначени\w*|получател\w*|дат[уаы]|срок\w*)[\s:—–-]*)*[\s.?!…]*$")
MAX_WORDS = 25


def parse(text: str) -> tuple[str, str, str, bool] | None:
    """Номер документа, слова между глаголом и номером, что изменить и назван ли документ словом или знаком «№»."""
    low = references.spoken(text)
    m = CHANGE_RE.match(low)
    if m is not None:
        return m.group("number"), m.group("before") or "", text[m.start("rest") :].strip(), True
    for rx in (BARE_CHANGE_RE, IN_DOC_RE):
        m = rx.match(low)
        if m is not None:
            return m.group("number"), "", text[m.start("rest") :].strip(), bool(m.group("doc"))
    return None


def about(text: str) -> bool:
    return parse(text) is not None and "?" not in text


SWAP_RE = re.compile(r"(?<![а-я])(?:перепута\w*|поменя\w*\s+местами|местами|наоборот|не\s+те|исправ\w*|поправ\w*)(?![а-я])")
SEGMENT_HEAD_RE = re.compile(r"^[\s,;:—–-]*(?:(?:это|должно\s+быть|пусть\s+будет|будет|надо|нужно|назначени\w*|а|и)[\s,;:—–-]+)*", re.IGNORECASE)


async def several_purposes(orch: Orchestrator, run: Run) -> bool:
    """«назначения перепутал, стеклодекору по счету 64, лаккраске по счету 1183»: каждому документу — своё назначение. Не
    разобрали — вопрос, а не документ со всей фразой в назначении (круг 3, А7). True — вызовы или вопрос готовы."""
    text = run.raw_message or run.message
    low = references.spoken(text)
    asked = re.search(r"назначени\w*|прызначэнн\w*", low) and (SWAP_RE.search(low) or corrections.ORDER_FIX_RE.search(low))
    if not asked and not run.purposes_turn:
        return False
    try:
        book = await payees.book(run)
        found = sorted(payees.mentions(text, book), key=lambda m: m.start)
        cps = payees.distinct(found)
        mine = {}
        for doc_id in run.session.made:
            doc = await run.gw.get_document(doc_id)
            if doc.status in EDITABLE_STATUSES and doc.type == "payment_order" and doc.payee is not None:
                mine.setdefault(doc.payee.id, []).append(doc)
    except BankError:
        return False
    if len(cps) < 2:
        return False
    rows = [(m, mine.get(m.cps[0].id, []) if m.one is not None else []) for m in found]
    if not any(docs for _, docs in rows):
        return False  # документов этого разговора этим получателям нет: обычный путь
    purposes_of: list[tuple[Document, str]] = []
    for n, (m, docs) in enumerate(rows):
        end = rows[n + 1][0].start if n + 1 < len(rows) else len(text)
        said = SEGMENT_HEAD_RE.sub("", text[m.end : end]).strip(" ,.;:—–-")
        said = re.sub(r"[\s,;]+(?:а|и|но)$", "", said).strip(" ,.;")
        if len(docs) == 1 and re.search(r"[а-яёa-z]{2,}", said.lower()):
            purposes_of.append((docs[0], said))
    if len(purposes_of) != len(rows) or len({d.id for d, _ in purposes_of}) != len(rows):
        _ask_purposes(run, [d for docs in mine.values() for d in docs])
        return True
    calls: list[ToolCall] = []
    run.view.replacing = []
    for n, (doc, said) in enumerate(purposes_of):
        call = call_of(run, doc)
        if call is None:
            _ask_purposes(run, [d for d, _ in purposes_of])
            return True
        purpose = (f"Оплата {said}" if re.match(r"(?:по|за)\s", references.spoken(said)) else expected.purpose_text(said))[:210]
        args = {**call[3], "counterparty_id": doc.payee.id, "amount": f"{doc.amount:.2f}", "purpose": purpose}  # type: ignore[union-attr]
        name = f"part_{run.turn}_{n}"
        run.part_resolved[name] = {"purpose": purpose, "amount": args["amount"]}
        run.part_text[name] = said
        calls.append(ToolCall(id=name, name=call[2], arguments=args))
        calls.append(ToolCall(id=f"fix_cancel_{run.turn}_{n}", name="cancel_document", arguments={"document_id": doc.id}))
        run.view.replacing.append(doc.id)
    run.code_calls = calls
    run.allowed_drafts |= {c.name for c in calls}
    run.log.emit("clarification", "user", result_brief=f"назначения нескольких документов: {len(purposes_of)}")
    return True


def _ask_purposes(run: Run, docs: list[Document]) -> None:
    for d in docs:
        run.facts.text(texts.label("doc_number"), d.number, step=None, event=run.gw.last_event_id)
        if d.amount is not None:
            run.facts.money(texts.label("doc_amount"), d.amount, d.currency, step=None, event=run.gw.last_event_id)
    run.session.pending = None
    run.view.resolved = {"purposes_of": "yes"}
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="other", question=texts.t("change.purposes", documents="; ".join(row(d) for d in docs[:4])), reason=texts.t("change.purposes_why"),
        options=[], operation="",
    )  # fmt: skip


async def ask(orch: Orchestrator, run: Run) -> bool:
    """«Измени платёж № 167: …». True — ход закончен (вопрос или честный отказ), False — не об этом или вызовы готовы."""
    found = parse(run.message)
    if found is None or "?" in run.message or run.view.attachment is not None:
        return False
    number, before, rest, named = found
    try:
        docs = await run.gw.list_documents(limit=100)
    except BankError:
        return False
    doc = next((d for d in docs if d.number == number), None)
    amount = run.session.doc_amount
    fresh = not named and amount is not None and f"{amount:.0f}" == number and run.session.last_ask is not None and run.turn - run.session.last_ask.turn <= 2
    if fresh and (doc is None or doc.status not in EDITABLE_STATUSES):
        return False  # «измени 500 на 600» после платежа на 500 — поправка суммы
    if doc is None:
        run.facts.text(texts.label("doc_number"), number, step=None, event=run.gw.last_event_id)
        return _say(run, "change.no_document", number=number)
    run.facts.text(texts.label("doc_number"), doc.number, step=None, event=run.gw.last_event_id)
    if doc.status not in EDITABLE_STATUSES:
        status = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()
        return _say(run, "change.late", **doc_words.values(doc), number=doc.number, status=status)
    call = call_of(run, doc)
    if call is None or orch.registry.get(call[2]) is None:
        return _say(run, "change.cannot", **doc_words.values(doc), number=doc.number)
    run.session.last_draft_call = call
    field = FIELD_RE.search(before)
    if field and rest:
        rest = f"{field.group(0)} {rest}"  # «измени назначение платежа № 167: за доставку»
    if BARE_WHAT_RE.match(references.spoken(rest)):
        _question(run, doc, call[2])
        return True
    if await apply(orch, run, doc, rest):
        return False
    _question(run, doc, call[2])
    return True


async def answer(orch: Orchestrator, run: Run, pending: Any) -> bool | None:
    """Ответ на «Что изменить в платеже № 167?». True — вызовы готовы, False — ход закончен, None — другое дело."""
    doc_id = pending.resolved.get("change_id")
    if not doc_id:
        return None
    text = run.message
    low = references.spoken(text).strip()
    try:
        doc = await run.gw.get_document(str(doc_id))
    except BankError:
        return None
    if undo.NO_RE.match(low) or undo.keeps(text) or intent.stops(text):
        run.session.pending = None
        _say(run, "change.kept", **doc_words.values(doc), number=doc.number)
        return False
    if doc.status not in EDITABLE_STATUSES:
        run.session.pending = None
        status = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()
        _say(run, "change.late", **doc_words.values(doc), number=doc.number, status=status)
        return False
    call = call_of(run, doc)
    if call is None:
        return None
    run.session.last_draft_call = call
    if not (intent.new_request(text, free_topic=True) and not _numbers_only(text)) and await apply(orch, run, doc, text):
        run.session.pending = None
        run.log.emit("clarification", "user", input={"answer": text, "topic": pending.topic}, result_brief=text[:120])
        return True
    if answers.kind(text, "other") is not None or BARE_WHAT_RE.match(low):
        run.rounds = pending.rounds
        _question(run, doc, call[2])
        return False
    return None


def call_of(run: Run, doc: Document) -> tuple[str, str, str, dict[str, Any]] | None:
    """Каким вызовом подготовлен документ: из этого разговора — запомненный, платёж из прошлых дней — по его полям."""
    made = run.session.made.get(doc.id)
    if made is not None and made.operation:
        return (doc.id, doc.number, made.operation, dict(made.args))
    last = run.session.last_draft_call
    if last is not None and run.session.labeler.unmask_text(str(last[0])) == doc.id:
        return last
    if doc.type == "payment_order" and doc.fields is not None and doc.fields.counterparty_id and doc.amount is not None:
        args: dict[str, Any] = {"counterparty_id": doc.fields.counterparty_id, "amount": f"{doc.amount:.2f}", "purpose": doc.fields.purpose or ""}
        if getattr(doc.fields, "invoice_id", None):
            args["invoice_id"] = doc.fields.invoice_id
        return (doc.id, doc.number, "create_payment_draft", args)
    return None


async def apply(orch: Orchestrator, run: Run, doc: Document, text: str) -> bool:
    """Названное в словах — поправка этого документа: вызовы отмены и нового документа готовы."""
    raw = run.raw_message or text  # «100 рублей» в продиктованном назначении остаются рублями, а не «100 BYN»
    fix = await fields(orch, run, doc, raw if corrections.explicit_purpose(raw) else answers.polite(takeback.last_said(text)))
    if not fix:
        return False
    old = (run.session.last_draft_call or ("", "", "", {}))[3].get("purpose")
    if old and "purpose" not in fix:
        run.view.resolved["purpose"] = str(old)  # прежнее назначение человек уже подтверждал
    calls = await orch._correction_calls(run, fix)
    if not calls:
        return False
    run.code_calls = calls
    run.allowed_drafts |= {c.name for c in calls}
    run.log.emit("clarification", "user", input={"correction": {k: str(v) for k, v in fix.items()}}, result_brief=f"правка документа № {doc.number}")
    return True


PURPOSE_WORDS_RE = re.compile(
    r"(?:назначени\w*|прызначэнн\w*)(?![а-яё])[^,;.]*|(?<![а-яё])(?:за|оплат\w*\s+(?:за|по))\s+[^,;.]*", re.IGNORECASE
)


async def fields(orch: Orchestrator, run: Run, doc: Document, text: str) -> dict[str, Any]:
    """Что названо: сумма («сто двадцать», «не 500, а 120»), получатель, назначение, дата."""
    if exact := corrections.explicit_purpose(text):
        return {"purpose": exact, "purpose_exact": True}
    said, _ = intent.normalize_money(text, about_money=True)
    low = references.spoken(said).strip()
    if len(low.split()) > MAX_WORDS:
        return {}
    out: dict[str, Any] = {}
    found = corrections.find(f"исправь: {said}", doc.amount, fresh=True)
    amounts = list(dict.fromkeys(a for a in takeback.amounts(said) if a > 0 and a != doc.amount)) if found is None or found.amount is None else [found.amount]
    if len(amounts) == 1:
        out["amount"] = amounts[0]
    # «назначение за стекло» — слова назначения: «Стеклодекор» из них получателем не становится
    whom = PURPOSE_WORDS_RE.sub(" ", said)
    try:
        book = await payees.book(run)
        named = payees.distinct(takeback.names(whom, [x for x in payees.mentions(whom, book) if payees.sure(whom, x)], book))
    except BankError:
        named = []
    mine = doc.fields.counterparty_id if doc.fields is not None else None
    others = [c for c in named if c.id != mine]
    if len(others) == 1:
        run.session.labeler.register_counterparty(others[0].name, others[0].unp, others[0].iban)
        out["recipient_id"] = others[0].id
    op = orch.registry.get(run.session.last_draft_call[2]) if run.session.last_draft_call else None
    model = set(op.input_model.model_fields) if op is not None else set()
    if when := corrections.WHEN_RE.search(f"на {low}") or re.fullmatch(r"(?:на\s+)?(?P<w>завтра|послезавтра|понедельник|вторник|среду|четверг|пятницу|\d{1,2}\s+[а-я]+|\d{1,2}\.\d{1,2}(?:\.\d{4})?)", low):
        if "when" in model:
            out["when"] = when.group("w")
            out.pop("amount", None)
    purpose = (found.purpose if found is not None else "") or corrections.short_purpose(said)
    if not purpose and not out and {"purpose", "description"} & model and not intent.user_amounts(said):
        plain = re.sub(r"^(?:назначени\w*|прызначэнн\w*)[\s:—–-]*(?:(?:на|пусть\s+будет|будет)\s+)?", "", text.strip(), flags=re.IGNORECASE).strip(" .«»\"")
        words = re.findall(r"[А-Яа-яЁёA-Za-z]{3,}", plain)
        if words and answers.kind(plain) is None and not intent.CANCEL_RE.search(low) and not intent.PAY_RE.search(low):
            purpose = plain
    if purpose:
        out["purpose"] = expected.purpose_text(purpose)[:210]
    return out


def _numbers_only(text: str) -> bool:
    return bool(intent.user_amounts(intent.normalize_money(text, about_money=True)[0])) and "?" not in text


def _question(run: Run, doc: Document, operation: str) -> None:
    run.session.pending = None
    if doc.amount is not None:
        run.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=None, event=run.gw.last_event_id)
    values = {**doc_words.values(doc), "number": doc.number, "amount": format_money(doc.amount, doc.currency) if doc.amount is not None else ""}
    key = "payment" if doc.type == "payment_order" else "other"
    run.view.resolved = {"change_id": doc.id}
    run.allowed_drafts = {operation}
    run.clarification = Clarification(
        topic="other", question=texts.t(f"change.ask_{key}", **values), reason=texts.t("change.why"), options=[], operation=operation,
    )  # fmt: skip


def _say(run: Run, key: str, **values: str) -> bool:
    run.summary_lines = [texts.t(key, **values)]
    run.summary_key = "answer"
    run.keep_template = True
    run.log.emit("verification", "system", result_brief="правка документа: ответ из текстов, без модели")
    return True

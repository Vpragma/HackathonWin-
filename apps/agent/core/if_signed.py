"""«Что будет, если я подпишу № 179?», «сколько останется, если подпишу?» — сколько спишется, кому, за что и сколько останется.

Отвечает код по документу и остатку банка; ничего не готовит и не подписывает (круг проверяющих 3, С3). Раньше в ответ шёл
только статус «Черновик» или остатки по счетам — посчитать предлагалось самому человеку.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core.references import spoken
from apps.agent.tools.repeats import status_day
from apps.common.bank import EDITABLE_STATUSES, BankError, DocStatus, Document
from apps.common.money import format_amount, format_date, format_money, q

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

_SIGN = r"(?:под|пад)пи(?:шу|шем|сать|саць)"
IF_RE = re.compile(
    r"(?<![а-я])(?:если|кали|когда)\s+(?:\S+\s+){0,5}?" + _SIGN + r"(?![а-я])"
    r"|(?<![а-я])" + _SIGN + r"\s+(?:\S+\s+){0,4}?(?:и\s+)?(?:что|сколько)\s+(?:тогда\s+|потом\s+)?(?:будет|останется|спишется|уйдет)"
    r"|(?:после|от)\s+(?:моей\s+)?подписи\s+(?:\S+\s+){0,3}?(?:останется|спишется|будет|уйдет)"
    r"|(?:останется|спишется|будет|уйдет)\s+(?:\S+\s+){0,3}?после\s+(?:моей\s+)?подписи"
)
ASK_RE = re.compile(r"(?<![а-я])(?:что|шт?о|сколько|кольки|куда|кому|как\w*|хватит|останется|спишется|уйдет)(?![а-я])")
ALL_RE = re.compile(r"(?<![а-я])(?:все|оба|обе|усе|их)(?![а-я])")
NUMBER_RE = re.compile(r"(?:№\s*|номер\w*\s*|(?<!\d))(\d{1,10})(?!\d)")


async def _waiting(run: Run) -> list[Document]:
    rows: list[Document] = []
    for status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE):
        rows += await run.gw.list_documents(status=status)
    return list({d.id: d for d in rows}.values())


async def _asked(run: Run, text: str) -> list[Document] | None:
    """О каких документах спросили: номер, «все», тот, о котором шла речь, единственный неподписанный. Не понять — None."""
    waiting = await _waiting(run)
    numbers = NUMBER_RE.findall(text)
    if numbers:
        named = [d for d in waiting if d.number in numbers]
        if not named:
            for number in numbers[:2]:
                named += await run.gw.list_documents(number=number)
        return named or None
    if ALL_RE.search(text) and not re.search(r"(?<![а-я])их\s+подпис", text):
        return waiting or None
    last = next((d for d in waiting if d.id == run.session.last_document_id), None)
    return [last] if last is not None else [waiting[0]] if len(waiting) == 1 else None


def _debit(doc: Document) -> Decimal:
    return q(doc.total_debit if doc.total_debit is not None else (doc.amount or Decimal("0")) + (doc.fee or Decimal("0")))


async def _lines(run: Run, docs: list[Document]) -> list[str]:
    from apps.agent.tools.wave2.common import rest_text

    total = q(sum((_debit(d) for d in docs), Decimal("0")))
    step = None
    out: list[str] = []
    for d in docs:
        run.facts.text(texts.label("doc_number"), d.number, step=step, event=None)
        values = {"doc_number": d.number, "total": format_money(_debit(d), d.currency)}
        run.facts.money(texts.label("total"), _debit(d), d.currency, step=step, event=None)
        fee = d.fee or Decimal("0")
        key = "line"
        if fee > 0 and d.amount is not None:
            key = "line_fee"
            values |= {"amount": format_amount(d.amount), "fee": format_amount(fee)}
            run.facts.money(texts.label("amount"), d.amount, d.currency, step=step, event=None)
            run.facts.money(texts.label("fee"), fee, d.currency, step=step, event=None)
        out.append(texts.t(f"if_signed.{key}", **values))
        who = d.payee.name if d.payee is not None else ""
        what = (d.fields.purpose if d.fields is not None else "") or ""
        if who and what:
            out.append(texts.t("if_signed.whom", counterparty=who, purpose=what))
        elif who:
            out.append(texts.t("if_signed.whom_only", counterparty=who))
    account = next((x for d in docs if (x := _account(d))), None)
    if account is not None and total > 0 and all(_account(d) == account for d in docs):
        bal = await run.gw.get_balance(account)
        overdraft = bal.overdraft or Decimal("0")
        after = q(bal.available - total)
        if len(docs) > 1:
            run.facts.money(texts.label("total"), total, docs[0].currency, step=step, event=None, source="calc")
            out.insert(0, texts.t("if_signed.together", total=format_money(total, docs[0].currency)))
        # сколько останется — в той же первой строке: об этом и спросили
        if after < 0:
            run.facts.money(texts.label("shortfall"), -after, docs[0].currency, step=step, event=None, source="calc")
            out[0] += " " + texts.t("if_signed.short", shortfall=format_money(-after, docs[0].currency))
        else:
            label = "own_after" if overdraft else "balance_after"
            run.facts.money(texts.label(label), q(after - overdraft), docs[0].currency, step=step, event=None, source="calc")
            if overdraft:
                run.facts.money(texts.label("available_after"), after, docs[0].currency, step=step, event=None, source="calc")
            out[0] += " " + rest_text(after, docs[0].currency, overdraft)
    out.append(texts.t("if_signed.only_you"))
    return out


def _account(doc: Document) -> str | None:
    return doc.fields.from_account_id if doc.fields is not None else doc.payer.account_id if doc.payer is not None else None


ENOUGH_RE = re.compile(r"(?<![а-я])(?:хват(?:ит|ает|ило)|хопиць|хапае|достаточно|потян(?:у|ем))(?![а-я])")
WAITING_RE = re.compile(
    r"(?<![а-я])(?:жд[уе]т|ждущ\w+|ожида\w+|чака\w+|висят|лежат|осталось|остались)\s+(?:\S+\s+){0,3}?(?:под|пад)пис\w*|(?<![а-я])(?:не\s*подписан\w*|непадписан\w*)|"
    r"(?<![а-я])на\s+(?:под|пад)пис(?:ь|и|ь?у)(?![а-я])|(?<![а-я])(?:подписать|падписаць)\s+(?:все|усе|всё)(?![а-я])"
)


async def _enough(run: Run, low: str) -> list[str] | None:
    """«Всё, что ждёт подписи, — хватит ли на это денег?»: сумма документов и доступное, без прогноза до конца месяца."""
    from apps.agent.tools.wave2.common import rest_text
    from apps.agent.tools.wave2.forecast import OUT_TYPES

    if not ENOUGH_RE.search(low) or not WAITING_RE.search(low) or NUMBER_RE.search(low):
        return None
    docs = [d for d in await _waiting(run) if d.type in OUT_TYPES and d.amount is not None and _account(d) is not None]
    if not docs:
        return [texts.t("if_signed.nothing")]
    account = _account(docs[0])
    docs = sorted((d for d in docs if _account(d) == account and d.currency == docs[0].currency), key=lambda d: d.created_at, reverse=True)
    currency = docs[0].currency
    total, bal = q(sum((_debit(d) for d in docs), Decimal("0"))), await run.gw.get_balance(account)
    event = run.gw.last_event_id
    run.facts.money(texts.label("total"), total, currency, step=None, event=None, source="calc")
    run.facts.money(texts.label("available"), bal.available, currency, step=None, event=event)
    after, overdraft = q(bal.available - total), bal.overdraft or Decimal("0")
    values = {"total": format_money(total, currency), "available": format_money(bal.available, currency)}
    if after < 0:
        run.facts.money(texts.label("shortfall"), -after, currency, step=None, event=None, source="calc")
        out = [texts.t("if_signed.waiting_short", shortfall=format_money(-after, currency), **values)]
    else:
        run.facts.money(texts.label("own_after" if overdraft else "balance_after"), q(after - overdraft), currency, step=None, event=None, source="calc")
        if overdraft:
            run.facts.money(texts.label("available_after"), after, currency, step=None, event=None, source="calc")
        out = [texts.t("if_signed.waiting_enough", rest=rest_text(after, currency, overdraft), **values)]
    for d in docs:
        run.facts.text(texts.label("doc_number"), d.number, step=None, event=None)
        run.facts.money(texts.label("total"), _debit(d), currency, step=None, event=None)
        who = d.payee.name if d.payee is not None else d.title or texts.t_or(f"doc_kinds.{d.type}", texts.t("doc_kinds.other"))
        out.append(texts.t("if_signed.waiting_row", doc_number=d.number, total=format_money(_debit(d), currency), who=who))
    return out


async def answer(orch: Orchestrator, run: Run) -> bool:
    """Ответить на вопрос «что будет, если подпишу». Не такой вопрос или документ не понятен — False, дальше обычный путь."""
    low = spoken(run.message)
    if run.resume_call is not None or run.code_calls:
        return False
    try:
        lines = await _enough(run, low)
    except BankError:
        lines = None
    if lines is not None:
        run.allowed_drafts = set()
        run.summary_lines, run.summary_key, run.keep_template = lines, "answer", True
        run.sources_ops = ["get_document_status", "get_balances"]
        run.log.emit("verification", "system", result_brief="«хватит ли на всё, что ждёт подписи»: сумма документов и остаток — из банка")
        return True
    if not IF_RE.search(low):
        return False
    if not (ASK_RE.search(low) or "?" in run.message):
        return False
    try:
        docs = await _asked(run, low)
        if docs is None:
            return False
        open_ = [d for d in docs if d.status in EDITABLE_STATUSES]
        if not open_:
            d = docs[0]
            status = texts.t_or(f"doc_status.{d.status.value}.label", d.status.value)
            day = format_date(status_day(d))
            lines = [texts.t("if_signed.done", doc_number=d.number, status=status, date=day)]
        elif (held := [d for d in open_ if d.fraud_hold is not None and not d.fraud_hold.can_sign]) and len(open_) == len(held):
            lines = [texts.t("if_signed.held", doc_number=held[0].number), *await _lines(run, held)]
        else:
            lines = await _lines(run, [d for d in open_ if d not in held])
    except BankError:
        return False
    run.allowed_drafts = set()
    run.summary_lines, run.summary_key, run.keep_template = lines, "answer", True
    run.session.last_document_id = docs[0].id
    run.log.emit("verification", "system", result_brief="«что будет, если подпишу»: сумма, остаток и получатель — из банка")
    return True

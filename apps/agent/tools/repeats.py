"""Двойная оплата: одно правило на новый платёж, повтор, регулярный, пакет и файл (круг проверяющих 2, пп. 13, 21, 51).

«Уже платили» — только то, что провёл банк или подписал человек. Неподписанный такой же черновик — другое: он ещё ждёт
подписи, и сам документ себя не считает. Ежемесячный платёж (три и больше с месячным шагом) окна в 30 дней не тревожит,
но второй раз за тот же месяц — похоже на двойную оплату: по дате прошлого и по периоду в назначении («за ноябрь 2026»).
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import OpContext, OpResult
from apps.common.agent_response import Check, ErrorInfo
from apps.common.bank import BankError, DocStatus, Document, Transaction
from apps.common.money import format_date, format_money

MONTHS_NOM = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь",
              "декабрь")  # fmt: skip
PERIOD_RE = re.compile(r"(?<![а-яё])за\s+(" + "|".join(MONTHS_NOM) + r")\s+((?:19|20)\d{2})(?!\d)", re.IGNORECASE)
INVOICE_RE = re.compile(r"сч[её]т\w*\s*№\s*([\w/-]+)", re.IGNORECASE)
PAID = frozenset({DocStatus.SIGNED, DocStatus.ACCEPTED, DocStatus.EXECUTED})
WAITING = frozenset({DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE})
GONE = frozenset({DocStatus.CANCELLED, DocStatus.REJECTED, DocStatus.EXPIRED})  # этим документом уже никто не заплатит
HISTORY_DAYS = 120  # столько истории хватает, чтобы узнать ежемесячный платёж
REGULAR_WINDOW = 3  # ежемесячному платежу тревога только в эти дни
CODE = "duplicate_30d"


def purpose_shape(purpose: str) -> str:
    """Назначение без периода: «Аренда … за ноябрь 2026» и «… за октябрь 2026» — одно и то же назначение."""
    return PERIOD_RE.sub("за <период>", re.sub(r"\s+", " ", purpose.strip().lower()))


def next_period(purpose: str) -> str:
    """«за ноябрь 2026» → «за декабрь 2026»: прошлый платёж этот период уже закрыл."""

    def bump(m: re.Match[str]) -> str:
        i = MONTHS_NOM.index(m.group(1).lower())
        year = int(m.group(2)) + (1 if i == 11 else 0)
        return f"за {MONTHS_NOM[(i + 1) % 12]} {year}"

    return PERIOD_RE.sub(bump, purpose, count=1)


LEAD_DAYS = 10  # за следующий месяц платят в последние дни текущего: раньше этот месяц в назначение сам не попадает


def too_early(purpose: str, today: date) -> bool:
    """Период назначения ещё далеко: «за январь 2027» первого декабря. «За декабрь 2026» 25 ноября и 1 декабря — нет."""
    m = PERIOD_RE.search(purpose or "")
    if m is None:
        return False
    start = date(int(m.group(2)), MONTHS_NOM.index(m.group(1).lower()) + 1, 1)
    return (start - today).days > LEAD_DAYS


def without_period(purpose: str) -> str:
    """«Аренда … за ноябрь 2026. Без НДС» → «Аренда …. Без НДС»."""
    return re.sub(r"\s+([.,;])", r"\1", re.sub(r"\s{2,}", " ", PERIOD_RE.sub("", purpose or ""))).strip()


def period_of(purpose: str | None) -> str:
    """«ноябрь 2026» из назначения или пусто."""
    m = PERIOD_RE.search(purpose or "")
    return f"{m.group(1).lower()} {m.group(2)}" if m else ""


def invoice_of(purpose: str | None) -> str:
    """Номер счёта из назначения: «Оплата по счёту № СВ-2611…» → «СВ-2611»."""
    m = INVOICE_RE.search(purpose or "")
    return m.group(1).lower() if m else ""


@dataclass
class Past:
    """Что уже было с этим получателем: проведённое и подписанное, тот же месяц, тот же период, такие же черновики."""

    since: date
    regular: bool = False
    recent: list[tuple[date, str]] = field(default_factory=list)  # (когда, номер документа) в окне
    month: list[tuple[date, str]] = field(default_factory=list)  # в этом календарном месяце
    period: tuple[str, date, Decimal] | None = None  # период из назначения, когда и сколько за него уплачено
    waiting: list[Document] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """Чем этот платёж похож на прежний: period | recent | month | pending | пусто."""
        if self.period is not None:
            return "period"
        if self.recent:
            return "recent"
        if self.regular and self.month:
            return "month"
        return "pending" if self.waiting else ""


def look(
    history: list[Transaction],
    docs: list[Document],
    *,
    cp_id: str,
    amount: Decimal,
    today: date,
    days: int,
    purpose: str = "",
    exclude: str | Collection[str] = "",
) -> Past:
    """Чистая функция: по выписке и документам — что уже было. `today` — день, на который готовится платёж; `exclude` —
    сам этот документ, если он уже создан, и те, что он заменяет."""
    skip = {exclude} if isinstance(exclude, str) else set(exclude)
    mine = [t for t in history if t.counterparty_id == cp_id and t.direction == "debit" and t.category != "bank_fee"]
    same = sorted((t for t in mine if t.amount == amount), key=lambda t: t.booked_at)
    gaps = [(b.booked_at.date() - a.booked_at.date()).days for a, b in zip(same, same[1:], strict=False)]
    regular = len(same) >= 3 and all(25 <= g <= 35 for g in gaps[-2:])
    past = Past(since=today - timedelta(days=REGULAR_WINDOW if regular else days), regular=regular)
    own = [d for d in docs if d.id not in skip and d.payee is not None and d.payee.id == cp_id and d.amount == amount]
    numbers = {d.id: d.number for d in docs}
    booked = {t.document_id for t in mine if t.document_id}
    moved = [(t.booked_at.date(), numbers.get(t.document_id or "", "")) for t in same]
    moved += [(d.created_at.date(), d.number) for d in own if d.status in PAID and d.id not in booked]
    moved.sort(key=lambda x: x[0])
    past.recent = [x for x in moved if past.since <= x[0] <= today]
    past.month = [x for x in moved if x[0].replace(day=1) == today.replace(day=1)]
    if number := invoice_of(purpose):
        # ежемесячный счёт с новым номером — не повтор прошлого; тот же номер — повтор, сколько бы ни прошло времени
        plain = [t for t in same if not invoice_of(t.purpose)]
        past.month = [(t.booked_at.date(), numbers.get(t.document_id or "", "")) for t in plain
                      if t.booked_at.date().replace(day=1) == today.replace(day=1)]  # fmt: skip
        paid_by = [t for t in mine if invoice_of(t.purpose) == number]
        past.recent = past.recent or [(t.booked_at.date(), numbers.get(t.document_id or "", "")) for t in paid_by]
    past.waiting = [d for d in own if d.status in WAITING]
    if wanted := period_of(purpose):
        paid = [t for t in mine if period_of(t.purpose) == wanted
                and (t.amount == amount or purpose_shape(t.purpose) == purpose_shape(purpose))]  # fmt: skip
        if paid:
            last = max(paid, key=lambda t: t.booked_at)
            past.period = (wanted, last.booked_at.date(), last.amount)
    return past


@dataclass(frozen=True)
class Twin:
    """О каких черновиках говорит предупреждение и что в нём сказано кроме них."""

    ids: tuple[str, ...]
    amount: Decimal
    rest: str = ""


def skipped(ctx: OpContext, *ids: str) -> set[str]:
    """Документы, с которыми новый не сравнивают: он сам и те, что он заменяет, — их отменяет этот же ход."""
    return {i for i in (*ids, *(getattr(ctx.session, "replacing", None) or [])) if i}


async def refresh(gw: Any, checks: list[Check], twins: dict[str, Twin]) -> None:
    """Черновик, о котором предупредили, уже отменён — этим ходом или до показа карточки: о нём не предупреждаем. Другой
    живой черновик или подписанный платёж предупреждение оставляют. Банк не ответил — остаётся как было."""
    for check in checks:
        twin = twins.get(check.text) if check.code == CODE else None
        if twin is None:
            continue
        try:
            docs = [await gw.get_document(i) for i in twin.ids]
        except BankError:
            continue
        left = next((d for d in docs if d.status not in GONE), None)
        if left is not None and left.id == twin.ids[0] and left.status in WAITING:
            continue
        said = twin.rest
        if left is not None:
            values = {"doc_number": left.number, "amount": format_money(twin.amount)}
            key = "warning_pending" if left.status in WAITING else "warning"
            found = texts.t(f"checks.{CODE}.{key}", **values, date=format_date(status_day(left)))
            said = f"{said} {found}".strip()
        check.result = "warning" if said else "passed"
        check.text = said or texts.t(f"checks.{CODE}.passed_gone")


def _text(past: Past, amount: Decimal) -> tuple[str, dict[str, Any]]:
    """(ключ текста проверки, подстановки)."""
    suffix = "_regular" if past.regular else ""
    if past.kind == "period":
        assert past.period is not None
        period, when, paid = past.period
        return "warning_period", {"period": period, "date": format_date(when), "amount": format_money(paid)}
    if past.kind in ("recent", "month"):
        when, number = (past.recent or past.month)[-1]
        values = {"date": format_date(when), "amount": format_money(amount), "doc_number": number}
        if past.kind == "month":
            return "warning_month", values
        return "warning" + suffix + ("" if number else "_plain"), values
    if past.kind == "pending":
        return "warning_pending", {"doc_number": past.waiting[0].number, "amount": format_money(amount)}
    return "passed" + suffix, {"date_from": format_date(past.since), "amount": format_money(amount)}


def check_of(ctx: OpContext, past: Past, amount: Decimal) -> Check:
    """Проверка для карточки подписи. Числа предупреждения — факты запроса: их показывают и ответ, и паспорт."""
    key, values = _text(past, amount)
    ids: list[str] = []
    step, event = ctx.step_id, ctx.gw.last_event_id
    if past.kind in ("period", "recent", "month"):
        when = past.period[1] if past.period is not None else (past.recent or past.month)[-1][0]
        ids.append(ctx.facts.date(texts.label("same_payment_date"), when, step=step, event=event).id)
        paid = past.period[2] if past.period is not None else amount
        ids.append(ctx.facts.money(texts.label("same_payment"), paid, step=step, event=event).id)
    rest = text = texts.t(f"checks.{CODE}.{key}", **values)
    if past.kind not in ("", "pending") and past.waiting:
        waits = {"doc_number": past.waiting[0].number, "amount": format_money(amount)}
        text += " " + texts.t(f"checks.{CODE}.warning_pending", **waits)
    if past.waiting and (twins := getattr(ctx.session, "twins", None)) is not None:
        ids = tuple(d.id for d in past.waiting)
        twins[text] = Twin(ids, amount, "" if past.kind == "pending" else rest)
    result = key.split("_")[0]
    return Check(code=CODE, result=result, text=text, fact_ids=ids, source="policy")  # type: ignore[arg-type]


def short(past: Past, amount: Decimal) -> str:
    """То же предупреждение одной короткой строкой — для ответа: длинная прячется под «Подробнее»."""
    if not past.kind:
        return ""
    key, values = _text(past, amount)
    if past.kind == "recent" and not values["doc_number"]:
        return texts.t(f"repeat_short.{past.kind}_plain", **values)
    return texts.t(f"repeat_short.{past.kind}", **values)


async def same_document(ctx: OpContext, err: BankError) -> Document | None:
    """Документ, из-за которого банк не создал второй такой же (`DUPLICATE_SUSPECTED`). Не прочитался — None."""
    d = err.details or {}
    dup = d.get("duplicate_of")
    doc_id = (dup or {}).get("id") if isinstance(dup, dict) else None
    doc_id = doc_id or d.get("duplicate_document_id") or d.get("document_id")
    try:
        return await ctx.gw.get_document(str(doc_id)) if doc_id else None
    except BankError:
        return None


def status_day(doc: Document) -> date:
    """Когда документ пришёл в нынешнее состояние: по истории банка, а нет её — последнее изменение."""
    moved = [s.at for s in doc.status_history if s.status == doc.status]
    return (moved[-1] if moved else doc.updated_at or doc.created_at).date()


def already_done(doc: Document | None, err: BankError, counterparty: str) -> ErrorInfo:
    """Такой же платёж уже подписан или исполнен: номер, день и состояние — из банка. «Уже был» — только про него."""
    if doc is None:
        return explain_bank_error(err, values={"counterparty": counterparty})
    values = {
        "doc_number": doc.number,
        "date": format_date(status_day(doc)),
        "status": texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value),
        "counterparty": counterparty,
        "amount": format_money(doc.amount) if doc.amount is not None else "",
    }
    info = texts.error_info("DUPLICATE_SUSPECTED", reason="done", values=values)
    for option in info.next:
        if option.id == "open_card":
            option.payload = {**option.payload, "document_id": doc.id}
    return info


async def same_or_error(
    ctx: OpContext,
    err: BankError,
    result: OpResult,
    *,
    cp_id: str,
    counterparty: str,
    account_id: str,
    amount: Decimal,
    purpose: str,
) -> Document | OpResult:
    """Второй такой же документ банк не создал. Прежний ещё не подписан — показываем его; подписан или исполнен — так и
    говорим. Сам себя документ повтором не считает."""
    doc = await same_document(ctx, err)
    if doc is None or doc.status not in WAITING:
        return OpResult(status="error", checks=result.checks, error=already_done(doc, err, counterparty))
    again, _ = await check(ctx, cp_id, account_id, amount, purpose=purpose, exclude=doc.id)
    said = texts.t(f"checks.{CODE}.passed_same", doc_number=doc.number)
    if again.result == "passed":
        again = Check(code=CODE, result="passed", text=said, source="policy")
    result.checks = [c for c in result.checks if c.code != CODE] + [again]
    result.summary_lines = [said, *[x for x in result.summary_lines if doc.number not in x]]
    ctx.session.last_document_id = doc.id
    ctx.facts.text(texts.label("draft_number"), doc.number, step=ctx.step_id, event=ctx.gw.last_event_id)
    return doc


async def read(
    ctx: OpContext, account_id: str, cp_id: str | None = None
) -> tuple[list[Transaction], list[Document]] | None:
    """Выписка и документы для проверки на повтор. Банк не ответил — None: так и скажем, «не проверено»."""
    today = ctx.today
    try:
        history = await ctx.gw.list_transactions(
            account_id, today - timedelta(days=HISTORY_DAYS), today, counterparty_id=cp_id, direction="debit",
            **({} if cp_id else {"limit": 1000}),
        )  # fmt: skip
        docs = await ctx.gw.list_documents(date_from=today - timedelta(days=31), limit=100)
    except BankError:
        return None
    return history, docs


async def check(
    ctx: OpContext,
    cp_id: str,
    account_id: str,
    amount: Decimal,
    *,
    purpose: str = "",
    on: date | None = None,
    exclude: str = "",
) -> tuple[Check, str]:
    """Проверка на двойную оплату одного платежа (Р-14): предупреждает, но не блокирует. Второе — строка хода работы."""
    data = await read(ctx, account_id, cp_id)
    if data is None:
        text = texts.t(f"checks.{CODE}.not_checked")
        return Check(code=CODE, result="not_checked", text=text, source="policy"), text
    past = look(*data, cp_id=cp_id, amount=amount, today=on or ctx.today, days=int(ctx.settings.policy_duplicate_days),
                purpose=purpose, exclude=skipped(ctx, exclude))  # fmt: skip
    found = check_of(ctx, past, amount)
    key, values = _text(past, amount)
    if past.kind == "recent" and values["doc_number"]:
        return found, texts.t("step_results.duplicate_found", **values)
    return found, found.text if past.kind else texts.t("step_results.duplicate_none", **values)

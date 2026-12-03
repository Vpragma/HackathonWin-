"""Чтения банка из ТЗ: остатки, платежи контрагенту, прогноз «хватит ли денег». Числа — из ответов банка, арифметика —
в Decimal; у каждого итога есть формула, у каждого пробела в данных — строка «этого в данных банка нет»."""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from apps.agent.core import topup
from apps.agent.tools.context import OpContext, OpResult, Shown
from apps.agent.tools.periods import Period, resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz import work
from apps.agent.tools.tz.common import (
    HISTORY_FROM,
    T,
    Z,
    all_payments,
    assume,
    call_option,
    choose,
    doc_no,
    gap,
    incoming,
    no_account_line,
    own_of,
    payee_book,
    payee_tail,
    payment_line,
    payments_to,
    purses,
    resolve_payee,
    said_differs,
    shown_of,
    tail,
)
from apps.common.agent_response import Assumption, ResponseView
from apps.common.money import format_date, format_money, parse_amount, q
from apps.common.operations import RiskClass

MAX_ROWS = 8
MAX_FULL = 40  # за названный период список — целиком
MONTHS_BACK = 3  # ежемесячным платёж считается, если уходил три прошлых месяца подряд
DAY_SPREAD = 3  # …в одни и те же числа: разброс не больше трёх дней
MONTH_NAMES = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
               "ноября", "декабря")  # fmt: skip


def _back(day: date, months: int) -> tuple[int, int]:
    """Год и месяц на столько месяцев раньше."""
    index = day.year * 12 + day.month - 1 - months
    return index // 12, index % 12 + 1


def monthly_due(rows: list[tuple[Any, Any, Any]], today: date) -> list[tuple[Any, Any, Any, date]]:
    """Ежемесячные платежи, которым в этом месяце ещё предстоит уйти: получателю платили в каждом из трёх прошлых
    месяцев, в одни и те же числа и на одну сумму, а в этом месяце ещё нет. Срок — то же число этого месяца."""
    months = [_back(today, k) for k in range(1, MONTHS_BACK + 1)]
    by_payee: dict[str, list[tuple[Any, Any, Any]]] = {}
    for row in rows:  # новые первыми
        by_payee.setdefault(row[0].counterparty_id or row[0].counterparty_name, []).append(row)
    found: list[tuple[Any, Any, Any, date]] = []
    for items in by_payee.values():
        when = [(r[0].booked_at.date(), r) for r in items]
        if any((d.year, d.month) == (today.year, today.month) for d, _ in when):
            continue  # в этом месяце уже уплачено
        last = [next(((d, r) for d, r in when if (d.year, d.month) == m), None) for m in months]
        if any(x is None for x in last):
            continue
        days = [d.day for d, _ in last]  # type: ignore[misc]
        amounts = {r[0].amount for _, r in last}  # type: ignore[misc]
        if max(days) - min(days) > DAY_SPREAD or len(amounts) != 1:
            continue
        t, acc, ev = last[0][1]  # type: ignore[index]
        due = date(today.year, today.month, min(days[0], calendar.monthrange(today.year, today.month)[1]))
        found.append((t, acc, ev, due))
    return sorted(found, key=lambda x: (x[3], x[0].counterparty_name))


async def incomes(ctx: OpContext, today: date) -> tuple[list[Any], date, date]:
    """Поступления за три прошлых месяца (если банк их отдаёт) и сам период."""
    year, month = _back(today, MONTHS_BACK)
    start = date(year, month, 1)
    year, month = _back(today, 1)
    end = date(year, month, calendar.monthrange(year, month)[1])
    accounts, _ = await ctx.gw.tracked("list_accounts")
    rows: list[Any] = []
    for acc in accounts:
        found, _ = await ctx.gw.tracked("list_transactions", acc.id, start, end, direction="credit", limit=500)
        rows += found
    return rows, start, end


async def income_lines(ctx: OpContext, result: OpResult, *, docs_seen: bool = False) -> list[str]:
    """Строки ответа о поступлениях: они есть в данных — сколько было и почему в расчёт не входят; нет — так и сказано.
    `docs_seen` — документы на подписи и в обработке прочитаны и учтены: «других предстоящих списаний нет» тогда неправда
    (С6, сценарий 7) — говорим только о комиссиях."""
    got, start, end = await incomes(ctx, ctx.today)
    fees = T("track.forecast.caveat_fees") if docs_seen else T("forecast.caveat_fees")
    if docs_seen:
        result.assumptions.append(Assumption(kind="other", text=T("track.forecast.gap_fees")))
    if not got:
        gap(result, "no_income")
        if not docs_seen:
            gap(result, "no_fees")
        return [T("track.forecast.caveat") if docs_seen else T("forecast.caveat")]
    total = q(sum((t.amount for t in got), Z))
    span = T("forecast.span", date_from=format_date(start), date_to=format_date(end))
    gap(result, "income_unknown")
    if not docs_seen:
        gap(result, "no_fees")
    return [
        T("forecast.income_seen", span=span, count=str(len(got)), total=format_money(total),
          average=format_money(q(total / MONTHS_BACK))),
        fees,
    ]  # fmt: skip


def _doc_line(d: Any) -> str:
    """«№ 20095232, ООО Бета — 720,00 BYN (ждёт подписи)» — документ в работе одной строкой."""
    return T("track.forecast.doc", number=d.number, counterparty=d.payee.name if d.payee else "",
             amount=format_money(d.amount, d.currency) if d.amount is not None else T("track.no_amount"),
             stage=T(f"track.forecast.stage.{work.stage(d)}"))  # fmt: skip


class Pending:
    """Документы в работе для прогноза: какие учтены (спишутся), какие нет и почему. Принятые банком учитываются всегда —
    они спишутся без новой подписи; ждущие подписи — если подходят под условия человека («только аренда и налоги»)."""

    def __init__(self, docs: list[Any], conds: list[str]) -> None:
        live = [d for d in docs if work.still_debits(d)]
        # учитываются все: принятые банком спишутся без подписи, ждущие подписи — уже подготовлены (прогноз — осторожный,
        # c6); не из названного человеком — отдельной строкой: не подпишете — останется на эту сумму больше
        self.counted = live
        self.other = [d for d in live if not work.in_bank(d) and not work.fits(conds, self.purpose(d), d.payee.name if d.payee else "")]
        self.left_out: list[Any] = []
        self.no_amount = [d for d in docs if work.stage(d) in ("draft", "ready") and (d.amount is None or d.amount <= 0)]

    @staticmethod
    def purpose(d: Any) -> str:
        return d.fields.purpose if d.fields is not None else str(d.details.get("purpose") or "")

    @property
    def any(self) -> bool:
        """Есть документы, которые ещё спишут деньги: «других предстоящих списаний нет» было бы неправдой."""
        return bool(self.counted or self.left_out)

    def on(self, account_id: str) -> Decimal:
        return q(sum((d.amount for d in self.counted if d.payer is not None and d.payer.account_id == account_id), Z))

    def lines(self, conds: list[str]) -> list[str]:
        out: list[str] = []
        if self.counted:
            out.append(T("track.forecast.docs", items="; ".join(_doc_line(d) for d in self.counted)))
        if self.other and conds:
            out.append(T("track.forecast.docs_other", items="; ".join(_doc_line(d) for d in self.other),
                         what=_cond_words(conds)))  # fmt: skip
        if self.no_amount:
            out.append(T("track.forecast.docs_no_amount", items="; ".join(_doc_line(d) for d in self.no_amount)))
        return out


def _cond_words(conds: list[str]) -> str:
    return ", ".join(T(f"track.forecast.cond.{c}") for c in conds)


# --- остатки ---------------------------------------------------------------------------------------------------------
class MoneyInput(OpInput):
    by_currency: bool = Field(default=False, description="Спросили остатки по валютам")
    accounts: list[str] = Field(default_factory=list, max_length=4, description="Последние 4 цифры названных счетов; пусто — все")
    each_account: bool = Field(default=False, description="По каждому счёту отдельно и итог")
    premise: Literal["one_account"] | None = Field(default=None, description="Человек считает, что счёт у него один")


async def _money_of(ctx: OpContext, result: OpResult, chosen: list[Any]) -> OpResult:
    """«Сколько на счёте 0020? Только этот счёт» — остаток названного счёта (или названных), без итога по остальным."""
    step = ctx.step_id
    lines: list[str] = []
    for p in chosen:
        if p.balance is None:
            lines.append(T("money.no_balance", acc=p.name))
            gap(result, "no_balance", acc=p.name)
            continue
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        result.fact_ids.append(fact.id)
        lines.append(T("answer.money_one", acc=p.name, amount=format_money(p.balance, p.acc.currency)))
    count = ctx.facts.count(T("label.balance_requests"), len(chosen), step=step, event=None, source="calc")
    lines.append(T("money.source", count=count.value))
    result.summary_lines, result.keep_lines, result.brief = lines, len(lines), lines[0]
    return result


async def tz_money(ctx: OpContext, args: MoneyInput) -> OpResult:
    found = await purses(ctx)
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    if not found:
        result.summary_lines = [T("money.no_accounts")]
        result.brief = T("money.no_accounts")
        gap(result, "no_accounts")
        return result
    if args.accounts:
        chosen, missing = own_of(found, args.accounts)
        if missing:
            line = no_account_line(found, missing)
            result.summary_lines, result.brief, result.keep_lines = [line], line, 1
            return result
        if len(chosen) < len([p for p in found if p.listed]):
            return await _money_of(ctx, result, chosen)
    lines: list[str] = []
    listed = [x for x in found if x.listed]
    if args.premise == "one_account" and len(listed) > 1:
        many = ctx.facts.count(T("answer.label_accounts"), len(listed), step=step, event=None, source="bank")
        result.fact_ids.append(many.id)
        lines.append(T("answer.premise_one_account", count=many.value, names=", ".join(x.name for x in listed)))
    parts: list[str] = []
    total = Z
    asked = 0
    for p in (x for x in found if x.listed):
        asked += 1
        if p.balance is None:
            lines.append(T("money.no_balance", acc=p.name))
            gap(result, "no_balance", acc=p.name)
            continue
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        result.fact_ids.append(fact.id)
        parts.append(fact.id)
        total += p.balance
        lines.append(T("money.account", acc=p.name, amount=format_money(p.balance, p.acc.currency)))
    if len(parts) > 1:
        fact = ctx.facts.money(T("label.total"), total, step=step, event=None, source="calc", derived_from=parts,
                               formula=" + ".join(parts))  # fmt: skip
        result.fact_ids.append(fact.id)
        lines.append(T("money.total", amount=format_money(total)))
        result.view = ResponseView(table_fact_ids=parts, total_fact_id=fact.id)
    for p in (x for x in found if not x.listed):
        if p.balance is None:
            continue
        asked += 1
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        result.fact_ids.append(fact.id)
        lines.append(T("money.foreign", acc=p.name, amount=format_money(p.balance, p.acc.currency)))
        gap(result, "foreign_account", acc=p.name)
    if args.by_currency and all(p.acc.currency.value == "BYN" for p in found):
        lines.append(T("plan.currency_one"))
    count = ctx.facts.count(T("label.balance_requests"), asked, step=step, event=None, source="calc")
    lines.append(T("money.source", count=count.value))
    result.summary_lines = lines
    result.keep_lines = len(lines)
    result.brief = T("money.brief", count=len(found))
    result.data_for_model = {"total": f"{total:.2f}", "accounts": len(found)}
    return result


MONEY = Operation(
    name="tz_money",
    catalog_no=53,
    risk=RiskClass.READ,
    input_model=MoneyInput,
    handler=tz_money,
    description_for_model="Остатки по каждому счёту клиента и общий итог. Вызывай, когда спрашивают, сколько денег.",
    section="accounts",
    example="Сколько у меня денег?",
)


# --- платежи контрагенту ---------------------------------------------------------------------------------------------
class PaymentsInput(OpInput):
    counterparty_id: str | None = Field(default=None, max_length=64, description="Контрагент из справочника банка")
    query: str | None = Field(default=None, max_length=80, description="Как человек назвал контрагента")
    mode: Literal["latest", "list", "total", "favorites", "track"] = Field(
        default="list",
        description="Последний, все, сумма, избранные документы (шаблоны) или track — где документ сейчас и почему",
    )
    document_id: str | None = Field(default=None, max_length=32, description="Номер документа — для mode=track")
    period: str | None = Field(default=None, max_length=60, description="Период словами: «в ноябре»")
    everyone: bool = Field(default=False, description="Все платежи клиента, а не одному контрагенту")
    date_from: date | None = Field(default=None, description="Начало периода точной датой (включительно)")
    date_to: date | None = Field(default=None, description="Конец периода точной датой (включительно)")
    accounts: list[str] = Field(default_factory=list, max_length=4, description="Последние 4 цифры счетов списания; пусто — все")
    statuses: list[Literal["draft", "ready", "processing", "suspended", "rejected", "executed", "all"]] = Field(
        default_factory=list, max_length=7, description="Какие документы показать; пусто — исполненные платежи"
    )
    premise: Literal["no_history"] | None = Field(default=None, description="Человек считает, что истории платежей нет")


def _period(ctx: OpContext, words: str | None, date_from: date | None = None, date_to: date | None = None) -> Period:
    if date_from or date_to:
        start, end = date_from or date_to, date_to or date_from
        return Period(start, end, "", True)  # type: ignore[arg-type]
    if not words:
        return Period(HISTORY_FROM, ctx.today, "", False)
    return resolve_period(words, ctx.today)


STAGES = {"draft": {"draft"}, "ready": {"ready"}, "processing": {"accepted", "held"}, "suspended": {"held"},
          "rejected": {"rejected"}, "executed": {"executed"}}  # fmt: skip


def _wanted(statuses: list[str]) -> set[str] | None:
    """Этапы документов, о которых спросили. None — не спрашивали (исполненные платежи и, если их нет, остальные)."""
    if not statuses:
        return None
    if "all" in statuses:
        return {"draft", "ready", "accepted", "held", "rejected", "executed"}
    return set().union(*(STAGES[s] for s in statuses if s in STAGES))


async def _other_docs(ctx: OpContext, cp: Any, period: Period, wanted: set[str] | None, accounts: set[str]) -> list[Any]:
    """Документы контрагента не в статусе «исполнен»: отклонённые, приостановленные, на подписи, черновики (К5)."""
    docs, _ev = await ctx.gw.tracked("list_documents", limit=500)
    head = cp.id.split("~", 1)[0]
    out = []
    for d in docs:
        if d.payee is None or d.status.value in ("CANCELLED", "EXPIRED"):
            continue
        if d.payee.id.split("~", 1)[0] != head and not (cp.unp and d.payee.unp == cp.unp):
            continue
        stage = _stage(d)
        if stage == "executed" or (wanted is not None and stage not in wanted):
            continue
        if period.explicit and not period.date_from <= d.created_at.date() <= period.date_to:
            continue
        if accounts and (d.payer is None or d.payer.account_id not in accounts):
            continue
        out.append(d)
    return out


def _doc_status(d: Any) -> str:
    from apps.agent import texts

    word = texts.t_or(f"doc_status.{d.status.value}.label", d.status.value).lower()
    if _stage(d) == "ready":
        word = texts.t_or("doc_status.AWAITING_SIGNATURE.label", word).lower()
    note = str(d.details.get("bank_note") or "").strip().rstrip(".")
    return f"{word} ({note})" if note else word


def _other_lines(ctx: OpContext, result: OpResult, cp: Any, docs: list[Any]) -> list[str]:
    items = []
    for d in docs[:MAX_ROWS]:
        result.fact_ids.append(ctx.facts.text(T("label.document"), d.number, step=ctx.step_id, event=None).id)
        amount = T("track.no_amount")
        if d.amount is not None:
            fact = ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount, d.currency,
                                   step=ctx.step_id, event=None)  # fmt: skip
            result.fact_ids.append(fact.id)
            amount = format_money(d.amount, d.currency)
        items.append(T("answer.payments_doc", number=d.number, date=format_date(d.created_at.date()), amount=amount, status=_doc_status(d)))
    return [T("answer.payments_other_status", counterparty=cp.name, items="; ".join(items))] if items else []


async def _everyone(ctx: OpContext, args: PaymentsInput) -> OpResult:
    """«Покажи мои платежи»: все исполненные платежи клиента. Истории нет — так и сказано, остаток показан."""
    period = _period(ctx, args.period, args.date_from, args.date_to)
    rows = await all_payments(ctx, period.date_from, period.date_to)
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    if args.accounts:
        chosen, missing = own_of(await purses(ctx), args.accounts)
        if missing:
            line = no_account_line(await purses(ctx), missing)
            result.summary_lines, result.brief, result.keep_lines = [line], line, 1
            return result
        rows = [r for r in rows if r[1].id in {p.acc.id for p in chosen}]
    span = T("spend.span", date_from=format_date(period.date_from), date_to=format_date(period.date_to))
    if not rows and period.explicit and await all_payments(ctx, date(2000, 1, 1), date(2100, 1, 1)):
        # спросили о платежах — и ответ о платежах, а не «трат нет» (q083)
        line = T("payments.none_period", span=span, place=T("spend.place_all"))
        result.summary_lines, result.brief, result.keep_lines = [line, T("payments.source")], line, 2
        return result
    if not rows:
        # платежей нет вовсе — «история пуста» и остаток, который есть (сценарий 14, q083, q089), за любой период
        lines = [T("payments.history_empty")]
        for p in (x for x in await purses(ctx) if x.listed and x.balance is not None):
            fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance or Z, step=step, event=p.event)
            result.fact_ids.append(fact.id)
            lines.append(T("money.account", acc=p.name, amount=format_money(p.balance or Z)))
        result.summary_lines = [*lines, T("payments.source")]
        result.brief = lines[0]
        gap(result, "no_income")
        return result
    lead = [T("answer.premise_history")] if args.premise == "no_history" else []
    if args.mode == "latest":
        # «мой последний проведённый платёж» — один, самый поздний: номер, дата, получатель, сумма, назначение, счёт
        last, acc, ev = rows[0]
        number = ctx.facts.text(T("label.document"), last.document_id or "", step=step, event=ev)
        amount = ctx.facts.money(T("label.payment", number=last.document_id or "", date=format_date(last.booked_at.date())), last.amount,
                                 last.currency, step=step, event=ev)  # fmt: skip
        when = ctx.facts.date(T("label.last_date"), last.booked_at.date(), step=step, event=ev)
        result.fact_ids += [number.id, amount.id, when.id]
        lines = [*lead, T("answer.latest_any", number=last.document_id or "", date=format_date(last.booked_at.date()),
                          counterparty=last.counterparty_name, amount=format_money(last.amount, last.currency)),
                 T("payments.purpose", purpose=last.purpose or "—"), T("payments.from_account", acc=tail(acc.iban)), T("payments.source")]  # fmt: skip
        result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
        result.shown = [shown_of(last)]
        return result
    ids: list[str] = []
    total = Z
    for t, _acc, ev in rows:
        fact = ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())),
                               t.amount, t.currency, step=step, event=ev)  # fmt: skip
        ids.append(fact.id)
        total += t.amount
    sum_fact = ctx.facts.money(T("label.planned"), total, step=step, event=None, source="calc", derived_from=ids,
                               formula=" + ".join(ids))  # fmt: skip
    count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=rows[0][2])
    result.fact_ids += [*ids, sum_fact.id, count.id]
    # за названный период — весь список («нашёл N» = показано N, К1); за всё время — первые строки
    limit = MAX_FULL if period.explicit else MAX_ROWS
    if period.explicit:
        span = T("spend.span", date_from=format_date(period.date_from), date_to=format_date(period.date_to))
        head = T("answer.everyone_span", span=span, count=count.value, amount=format_money(total))
    else:
        head = T("payments.everyone", count=count.value, amount=format_money(total))
    body = [T("payments.row_named", number=t.document_id or "", date=format_date(t.booked_at.date()),
              amount=format_money(t.amount, t.currency), counterparty=t.counterparty_name) for t, _a, _e in rows[:limit]]  # fmt: skip
    more = [T("payments.more", count=str(len(rows) - limit))] if len(rows) > limit else []
    undone: list[str] = []
    if period.explicit:
        # отклонённые и приостановленные — тоже платежи (запись 11:45, п. 3): названы отдельно, в итог не входят
        docs, _ev = await ctx.gw.tracked("list_documents", limit=500)
        ids_ = {r[1].id for r in rows} if args.accounts else None
        waiting = [d for d in docs if d.payee is not None and _stage(d) in ("rejected", "held", "accepted")
                   and period.date_from <= d.created_at.date() <= period.date_to
                   and (ids_ is None or (d.payer is not None and d.payer.account_id in ids_))]  # fmt: skip
        if waiting:
            items = []
            for d in waiting:
                result.fact_ids.append(ctx.facts.text(T("label.document"), d.number, step=step, event=None).id)
                if d.amount is not None:
                    result.fact_ids.append(ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())),
                                                           d.amount, d.currency, step=step, event=None).id)  # fmt: skip
                items.append(T("answer.payments_doc", number=d.number, date=format_date(d.created_at.date()),
                               amount=format_money(d.amount, d.currency) if d.amount is not None else T("track.no_amount"),
                               status=f"{_doc_status(d)}, {d.payee.name}"))  # fmt: skip
            undone = [T("answer.everyone_not_done", items="; ".join(items))]
        coming = await incoming(ctx, period.date_from, period.date_to)
        if ids_ is not None:
            coming = [r for r in coming if r[1].id in ids_]
        if coming:
            got = []
            for t, _acc, ev in coming:
                result.fact_ids.append(ctx.facts.money(T("answer.label_receipt", number=doc_no(t), date=format_date(t.booked_at.date())),
                                                       t.amount, t.currency, step=step, event=ev).id)  # fmt: skip
                got.append(T("answer.dup_row", number=doc_no(t), date=format_date(t.booked_at.date()), status=format_money(t.amount, t.currency)))
            undone.append(T("answer.everyone_incoming", items="; ".join(got)))
    result.summary_lines = [*lead, head, *body, *more, *undone, T("payments.source")]
    result.keep_lines = len(result.summary_lines)
    result.shown = [shown_of(t) for t, _a, _e in rows[:limit]]
    result.brief = head
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=sum_fact.id)
    gap(result, "no_income")
    return result


async def _favorites(ctx: OpContext) -> OpResult:
    """Избранные документы — шаблоны этого банка: повторить любой можно кнопкой или словами «заплати по шаблону …»."""
    docs, ev = await ctx.gw.tracked("list_documents", limit=500)
    marked = [d for d in docs if d.details.get("favorite") and d.payee is not None and d.amount is not None]
    if not marked:
        line = T("fav.none")
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    lines = [T("fav.head", count=str(len(marked)))]
    options = []
    for i, d in enumerate(marked[:MAX_ROWS], start=1):
        fact = ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount,
                               d.currency, step=ctx.step_id, event=ev)  # fmt: skip
        lines.append(T("payments.row_named", number=d.number, date=format_date(d.created_at.date()),
                       amount=fact.value + " " + (fact.unit or ""), counterparty=d.payee.name))  # fmt: skip
        options.append(call_option(i, T("fav.repeat", number=d.number, counterparty=d.payee.name), "tz_payment",
                                   document_id=d.id))  # fmt: skip
    asked = choose(PAYMENTS.name, "fav_pick", options)
    asked.clarification.question = "\n".join([*lines, asked.clarification.question])  # type: ignore[union-attr]
    return asked


MAX_TRACK = 60  # «нашёл N» — показаны все N (К1, сценарий 22): «И ещё N» — только если документов больше, чем бывает


def _stage(doc: Any) -> str:
    return work.stage(doc)


def _track_order(docs: list[Any], groups: list[str]) -> list[Any]:
    """Сначала группы, которые назвал человек («что на подписи», «почему отклонили»), затем остальное — в порядке этапов."""
    rank = {s: i for i, s in enumerate(work.STAGES)}
    asked = [s for g in groups for s in work.GROUPS[g]]
    first = {s: i for i, s in enumerate(asked)}
    return sorted(docs, key=lambda d: (first.get(_stage(d), len(asked)), rank[_stage(d)]))


def _track_amount(ctx: OpContext, docs: list[Any]) -> list[Any]:
    """«Почему отклонили платёж Ипсилону на 3 900?»: названа сумма — только документы на эту сумму, если такие есть."""
    from apps.agent.core.intent import user_amounts

    said = {a for a in user_amounts(ctx.session.message or "") if a > 0}
    same = [d for d in docs if d.amount is not None and d.amount in said]
    return same or docs


HEAD_GROUPS = (("draft", ("draft",)), ("ready", ("ready",)), ("work", ("accepted", "held")), ("rejected", ("rejected",)),
               ("executed", ("executed",)))  # fmt: skip


def _track_head(docs: list[Any]) -> str:
    """«Документов: 5 — черновик: 1, ждут вашей подписи: 1, в обработке банка: 1, отклонено: 2.» Черновик и готовый к
    подписи — разные этапы (k1b): счёт по этапам — ровно по показанным строкам."""
    counts = {g: sum(1 for d in docs if _stage(d) in stages) for g, stages in HEAD_GROUPS if g != "executed"}
    parts = [T(f"track.group.{g}", count=str(n)) for g, n in counts.items() if n]
    working = sum(counts.values())
    done = any(_stage(d) == "executed" for d in docs)
    # «Документов: 6» читалось как «у вас 6 документов» (s22): считаем только те, что в работе; исполненный — для сравнения
    return T("track.found_done" if done else "track.found", count=str(working), groups=", ".join(parts))


PURPOSE_ASKED_RE = re.compile(r"(?<![а-яё])(?:назначени\w*|за\s+что|основани\w*)(?![а-яё])")


async def _track(ctx: OpContext, args: PaymentsInput) -> OpResult:
    """«Где мой платёж?», «дошли ли деньги?», «почему платёж не прошёл?»: этап документа, что он значит и что делать.
    Приём банком — не исполнение, исполнение у плательщика — не зачисление у получателя; отказ с кодом причины — деньги
    не двигались. Всё — из статуса и реквизитов документа в банке.

    Список полный (К1): «на подписи и в обработке» — все документы с такими этапами, первой строкой — сколько каких;
    отклонённые и приостановленные — тоже платежи (К5); платёж, который идёт на счёт, уже отклонённый как закрытый, —
    с предупреждением (С9)."""
    step = ctx.step_id
    docs, ev = await work.documents(ctx)
    every = list(docs)
    result = OpResult(summary_key="answer", keep_template=True)
    groups = work.asked_groups(ctx.session.message or "")

    def only(line: str) -> OpResult:
        result.summary_lines, result.brief, result.keep_lines = [line, T("track.source")], line, 2
        return result

    if args.document_id:
        wanted = args.document_id.lstrip("№ ").strip()
        picked = [d for d in docs if wanted in (d.id, d.number)]
        if not picked:
            return only(T("track.no_document", number=wanted))
    else:
        if args.counterparty_id or args.query:
            cp = await resolve_payee(ctx, PAYMENTS.name, args.counterparty_id, args.query, args.model_dump(exclude_none=True))
            if isinstance(cp, OpResult):
                return cp
            head = cp.id.split("~", 1)[0]
            docs = [d for d in docs if d.payee.id.split("~", 1)[0] == head or (cp.unp and d.payee.unp == cp.unp)]
            if not docs:
                return only(T("track.none_for", counterparty=cp.name))
        # всё, что ещё в работе или не прошло; последний исполненный — когда об этапах не спрашивали или спросили о нём
        open_ones = [d for d in docs if _stage(d) != "executed"]
        done = [d for d in docs if _stage(d) == "executed"]
        wants_done = not groups or "executed" in groups
        picked = [*open_ones, *(done[:1] if wants_done else [])]
        picked = _track_amount(ctx, _track_order(picked, groups))
        if not picked:
            return only(T("track.nothing"))
    why = bool(groups) and groups[0] == "rejected" and bool(work.WHY_RE.search(work.low(ctx.session.message or "")))
    # первая строка — ответ: «почему отклонили» — сам отказ с причиной; список — сколько каких документов
    lines: list[str] = [_track_head(picked)] if len(picked) > 1 and not why else []
    for d in picked[:MAX_TRACK]:
        when = d.created_at.date()
        number = ctx.facts.text(T("label.document"), d.number, step=step, event=ev)
        result.fact_ids.append(number.id)
        amount = ""
        if d.amount is not None:
            fact = ctx.facts.money(T("label.payment", number=d.number, date=format_date(when)), d.amount, d.currency,
                                   step=step, event=ev)  # fmt: skip
            result.fact_ids.append(fact.id)
            amount = format_money(d.amount, d.currency)
        lines.append(T("track.head", number=d.number, date=format_date(when), amount=amount or T("track.no_amount"),
                       counterparty=d.payee.name))  # fmt: skip
        moved = {s.status.value: format_date(s.at.date()) for s in d.status_history}
        note = str(d.details.get("bank_note") or "").strip()
        key = "rejected_closed" if _stage(d) == "rejected" and work.CLOSED_RE.search(note) else _stage(d)
        lines.append(T(f"track.{key}", received=moved.get("ACCEPTED", format_date(when)),
                       executed=moved.get("EXECUTED", format_date(when)), note=note,
                       acc=tail(d.payer.iban) if d.payer else "", reference=str(d.details.get("reference") or "—")))  # fmt: skip
        if len(picked) == 1 and d.fields is not None and d.fields.purpose and PURPOSE_ASKED_RE.search(work.low(ctx.session.message or "")):
            # «за что был этот платёж? покажи назначение» — назначение сразу под номером, а не только этап (№ 106)
            lines.insert(len(lines) - 1, T("payments.purpose", purpose=d.fields.purpose))
        twin = work.closed_twin(d, every)
        if twin is not None:
            # платёж идёт на счёт, который банк получателя уже отклонил как закрытый (С9): сказать до того, как отклонят снова
            ctx.facts.text(T("label.document"), twin.number, step=step, event=ev)
            lines.append(T("track.closed_account", number=d.number, acc=payee_tail(d.payee.iban), rejected=twin.number,
                           date=format_date(twin.created_at.date())))  # fmt: skip
    if len(picked) > MAX_TRACK:
        lines.append(T("track.more", count=str(len(picked) - MAX_TRACK)))
    lines.append(T("track.source"))
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    result.data_for_model = {"documents": len(picked), "shown": min(len(picked), MAX_TRACK)}
    if len(picked) == 1 and picked[0].payee is not None:
        # «повтори причину отказа проще» — о нём же, а не обо всех документах в работе (№ 116)
        d = picked[0]
        result.shown = [Shown(kind="document", id=d.id, title=d.title, counterparty_id=d.payee.id,
                              counterparty_name=d.payee.name, amount=d.amount, number=d.number)]  # fmt: skip
    return result


async def _by_number(ctx: OpContext, args: PaymentsInput) -> OpResult:
    """«За что был платёж № 20095195?», «покажи платёж 20095193»: сам документ — дата, получатель, сумма, назначение,
    счёт и статус (не этапы, как у «где мой платёж»). Поступление по номеру — тоже."""
    step = ctx.step_id
    wanted = (args.document_id or "").lstrip("№ ").strip()
    result = OpResult(summary_key="answer", keep_template=True)
    docs, ev = await ctx.gw.tracked("list_documents", limit=500)
    doc = next((d for d in docs if wanted in (d.id, d.number)), None)
    if doc is None:
        rows = await incoming(ctx, HISTORY_FROM, ctx.today)
        hit = next((r for r in rows if doc_no(r[0]) == wanted), None)
        if hit is None:
            line = T("track.no_document", number=wanted)
            result.summary_lines, result.brief, result.keep_lines = [line, T("track.source")], line, 2
            return result
        t, acc, ev_in = hit
        number = ctx.facts.text(T("label.document"), wanted, step=step, event=ev_in)
        amount = ctx.facts.money(T("answer.label_receipt", number=wanted, date=format_date(t.booked_at.date())), t.amount, t.currency,
                                 step=step, event=ev_in)  # fmt: skip
        when = ctx.facts.date(T("label.last_date"), t.booked_at.date(), step=step, event=ev_in)
        result.fact_ids += [number.id, amount.id, when.id]
        lines = [T("answer.incoming_head", number=wanted, date=format_date(t.booked_at.date()), amount=format_money(t.amount, t.currency),
                   acc=tail(acc.iban)), T("payments.purpose", purpose=t.purpose or "—"), T("answer.income_source")]  # fmt: skip
        result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
        return result
    when_day = doc.created_at.date()
    number = ctx.facts.text(T("label.document"), doc.number, step=step, event=ev)
    when = ctx.facts.date(T("label.last_date"), when_day, step=step, event=ev)
    result.fact_ids += [number.id, when.id]
    amount_text = T("track.no_amount")
    if doc.amount is not None:
        fact = ctx.facts.money(T("label.payment", number=doc.number, date=format_date(when_day)), doc.amount, doc.currency, step=step, event=ev)
        result.fact_ids.append(fact.id)
        amount_text = format_money(doc.amount, doc.currency)
    purpose = (doc.fields.purpose if doc.fields is not None else "") or "—"
    lines = [T("answer.doc_head", number=doc.number, date=format_date(when_day), counterparty=doc.payee.name if doc.payee else "—",
               amount=amount_text), T("payments.purpose", purpose=purpose)]  # fmt: skip
    if doc.payer is not None:
        lines.append(T("payments.from_account", acc=tail(doc.payer.iban)))
    lines += [T("answer.doc_status", status=_doc_status(doc)), T("payments.source")]
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    return result


async def tz_payments(ctx: OpContext, args: PaymentsInput) -> OpResult:
    if args.mode == "favorites":
        return await _favorites(ctx)
    if args.document_id and args.mode in ("latest", "list"):
        return await _by_number(ctx, args)
    if args.mode == "track":
        return await _track(ctx, args)
    if args.everyone and not args.counterparty_id and not args.query:
        return await _everyone(ctx, args)
    mine = {k: v for k, v in args.model_dump(exclude_none=True, mode="json").items() if v != []}
    cp = await resolve_payee(ctx, PAYMENTS.name, args.counterparty_id, args.query, mine)
    if isinstance(cp, OpResult):
        return cp
    period = _period(ctx, args.period, args.date_from, args.date_to)
    rows = await payments_to(ctx, cp, period.date_from, period.date_to)
    step = ctx.step_id
    span = {"date_from": format_date(period.date_from), "date_to": format_date(period.date_to)}
    # «Эпсилону» — а в справочнике «Ипсилон»: молча не подменяем, говорим, кого нашли (q086)
    other_name = [T("answer.payee_said_other", said=args.query.strip(), name=cp.name)] if args.query and said_differs(args.query, cp.name) else []
    acc_ids: set[str] = set()
    if args.accounts:
        found = await purses(ctx)
        chosen, missing = own_of(found, args.accounts)
        if missing:
            line = no_account_line(found, missing)
            return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line, keep_lines=1)
        acc_ids = {p.acc.id for p in chosen}
        rows = [r for r in rows if r[0].account_id in acc_ids]
    wanted = _wanted(list(args.statuses))
    if wanted is not None and "executed" not in wanted:
        rows = []  # спросили только неисполненные документы
    # исполненных нет или спросили и другие статусы — документы контрагента в других статусах (К5: отклонённый — тоже платёж)
    shown = None if wanted is None or wanted == {"executed"} else wanted  # «отклонённые не считай»: их нет в сумме, но они названы
    others = await _other_docs(ctx, cp, period, shown, acc_ids) if not rows or (wanted and wanted - {"executed"}) else []
    if not rows and (others or wanted is not None):
        result = OpResult(summary_key="answer", keep_template=True)
        words = T("spend.span", **span) if period.explicit else T("answer.span_all")
        none = "answer.payments_none_executed" if wanted is None or "executed" in wanted else "answer.payments_none_status"
        zero = ctx.facts.money(T("label.paid_total", counterparty=cp.name), Z, step=step, event=None, source="calc")
        result.fact_ids.append(zero.id)
        lines = [*other_name, T(none, counterparty=cp.name, span=words), *_other_lines(ctx, result, cp, others), T("payments.source")]
        result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
        return result
    if not rows:
        if period.explicit:
            options = [
                call_option(1, T("ask.empty.all_time"), PAYMENTS.name, counterparty_id=cp.id, mode=args.mode),
                call_option(2, T("ask.empty.other_payee"), PAYMENTS.name, mode=args.mode, period=args.period),
            ]
            return choose(PAYMENTS.name, "empty", options, counterparty=cp.name, **span)
        others = [c for c in await payee_book(ctx) if c.id != cp.id]
        if others:
            options = [call_option(i, c.name, PAYMENTS.name, counterparty_id=c.id, mode=args.mode)
                       for i, c in enumerate(others, start=1)]  # fmt: skip
            return choose(PAYMENTS.name, "empty_all", options, counterparty=cp.name)
        line = T("payments.none", counterparty=cp.name)
        return OpResult(summary_lines=[line, T("payments.source")], summary_key="answer", keep_template=True, brief=line)
    result = OpResult(summary_key="answer", keep_template=True)
    result.shown = [shown_of(t) for t, _ in rows[:MAX_ROWS]]
    if period.explicit and args.period:
        assume(result, "period", words=args.period or "", **span)
    if args.mode == "latest":
        last, ev = rows[0]
        amount = ctx.facts.money(T("label.last_amount", counterparty=cp.name), last.amount, last.currency, step=step, event=ev)
        when = ctx.facts.date(T("label.last_date"), last.booked_at.date(), step=step, event=ev)
        number = ctx.facts.text(T("label.document"), last.document_id or "", step=step, event=ev)
        result.fact_ids += [amount.id, when.id, number.id]
        accounts, _ = await ctx.gw.tracked("list_accounts")
        account = next((tail(a.iban) for a in accounts if a.id == last.account_id), "")
        result.summary_lines = [
            *other_name,
            T("payments.latest", counterparty=cp.name, number=last.document_id or "",
              date=format_date(last.booked_at.date()), amount=format_money(last.amount, last.currency)),
            T("payments.purpose", purpose=last.purpose),
            T("payments.from_account", acc=account),
            T("payments.source"),
        ]  # fmt: skip
        result.brief = result.summary_lines[0]
        result.keep_lines = len(result.summary_lines)
        result.view = ResponseView(headline_fact_id=amount.id, headline_label=T("label.last_amount", counterparty=cp.name))
        result.shown = [shown_of(last)]  # «за что был этот платёж?» — о нём (№ 106)
        return result
    ids: list[str] = []
    total = Z
    for t, ev in rows:
        fact = ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())),
                               t.amount, t.currency, step=step, event=ev)  # fmt: skip
        ids.append(fact.id)
        total += t.amount
    sum_fact = ctx.facts.money(T("label.paid_total", counterparty=cp.name), total, step=step, event=None, source="calc",
                               derived_from=ids, formula=" + ".join(ids))  # fmt: skip
    count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=rows[0][1])
    result.fact_ids += [*ids, sum_fact.id, count.id]
    key = "payments.total" if period.explicit else "payments.total_all"
    head = T(key, counterparty=cp.name, amount=format_money(total), count=count.value, **span)
    limit = MAX_FULL if period.explicit else MAX_ROWS  # за названный период — все платежи, без «и ещё N»
    result.summary_lines = [*other_name, head, *(payment_line(t) for t, _ in rows[:limit])]
    if len(rows) > limit:
        result.summary_lines.append(T("payments.more", count=str(len(rows) - limit)))
    if others and wanted:
        result.summary_lines += _other_lines(ctx, result, cp, others)
    result.summary_lines.append(T("payments.source"))
    result.keep_lines = len(result.summary_lines)
    result.brief = head
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=sum_fact.id)
    return result


PAYMENTS = Operation(
    name="tz_payments",
    catalog_no=54,
    risk=RiskClass.READ,
    input_model=PaymentsInput,
    handler=tz_payments,
    description_for_model="Платежи контрагенту: последний (номер, дата, сумма, назначение), список или сумма за период.",
    section="payments",
    example="Найди последний платёж Альфе",
)


# --- прогноз ---------------------------------------------------------------------------------------------------------
class ForecastInput(OpInput):
    mode: Literal["repeat_period", "regular", "amount", "plan", "upcoming"] = Field(
        default="regular",
        description="repeat_period — повторить все платежи периода; regular — регулярные платежи; amount — один платёж; "
        "upcoming — сколько и кому предстоит регулярных; plan — траты по столько-то за раз столько-то раз",
    )
    period: str | None = Field(default=None, max_length=60, description="Период словами: «в ноябре»")
    amount: str | None = Field(default=None, max_length=20, description="Сумма платежа, о котором спрашивают")
    per_low: str | None = Field(default=None, max_length=20, description="Для plan: наименьшая трата за раз")
    per_high: str | None = Field(default=None, max_length=20, description="Для plan: наибольшая трата за раз")
    times: int | None = Field(default=None, ge=1, le=5000, description="Для plan: сколько раз или дней")
    extra: str | None = Field(default=None, max_length=20, description="Для plan: прочие названные суммы вместе")
    extra_name: str | None = Field(default=None, max_length=30, description="Для plan: на что прочая сумма")
    only: str | None = Field(
        default=None, max_length=120,
        description="Условия человека: что именно он будет платить («только аренда, налоги и взносы», «аренда и связь»)",
    )  # fmt: skip


async def tz_forecast(ctx: OpContext, args: ForecastInput) -> OpResult:
    step = ctx.step_id
    result = OpResult(summary_key="answer", keep_template=True)
    found = [p for p in await purses(ctx) if p.listed]
    if not found:
        result.summary_lines = [T("money.no_accounts")]
        gap(result, "no_accounts")
        return result
    have: dict[str, Decimal] = {}
    balance_ids: list[str] = []
    for p in found:
        if p.balance is None:
            gap(result, "no_balance", acc=p.name)
            continue
        fact = ctx.facts.money(T("label.balance", acc=p.name), p.balance, p.acc.currency, step=step, event=p.event)
        balance_ids.append(fact.id)
        have[p.acc.id] = p.balance
    if not have:
        # банк не отдал ни одного остатка: считать не из чего — и ни одного числа (К3)
        result.summary_lines = [T("forecast.balance_unknown")]
        result.brief = result.summary_lines[0]
        return result
    balance = q(sum(have.values(), Z))
    asked = parse_amount(args.amount) if args.amount else None
    # «если пополнение будет в 5000» — это приход, а не платёж (запись 02.12 08:15, п. 4)
    top = topup.said(ctx.session.message)
    if top and args.mode == "amount" and asked == top:
        args = args.model_copy(update={"mode": "regular", "amount": None})
    # документы на подписи и в обработке — тоже предстоящие списания (С6, сценарий 7); условия человека — из его слов
    docs, docs_ev = await work.documents(ctx)
    conds = work.conditions(ctx.session.message or "", args.only)
    if args.mode == "amount" and asked is not None and asked > 0:
        return await _one_payment(ctx, result, [p for p in found if p.balance is not None], asked, Pending(docs, []), docs_ev)
    if args.mode == "upcoming":
        return await _upcoming(ctx, result)
    if args.mode == "plan" and args.per_low and args.times and args.times <= 5 and not args.extra and args.per_high in (None, args.per_low):
        # «два перевода по 30 000» — это 60 000 разом, а не план ежедневных трат (q069): считаем как один платёж на сумму
        per = parse_amount(args.per_low)
        if per is not None and per > 0:
            result.assumptions.append(Assumption(kind="other", text=T("track.forecast.times", times=str(args.times), per=format_money(per),
                                                                      total=format_money(q(per * args.times)))))  # fmt: skip
            return await _one_payment(ctx, result, [p for p in found if p.balance is not None], q(per * args.times), Pending(docs, []), docs_ev)
    if args.mode == "plan" and args.per_low and args.times:
        return await _plan(ctx, result, args, balance, balance_ids, Pending(docs, conds), docs_ev)
    due_dates: dict[str, date] = {}
    if args.mode == "repeat_period" and resolve_period(args.period or "в прошлом месяце", ctx.today).date_from >= ctx.today.replace(day=1):
        # «хватит ли на аренду и связь в декабре» — декабрь ещё идёт: повторять нечего, считаем ожидаемые платежи
        args = args.model_copy(update={"mode": "regular", "period": None})
    if args.mode == "repeat_period":
        period = resolve_period(args.period or "в прошлом месяце", ctx.today)
        rows = await all_payments(ctx, period.date_from, period.date_to)
        span = T("forecast.span", date_from=format_date(period.date_from), date_to=format_date(period.date_to))
        assume(result, "same_amounts", span=span)
        planned = [(t, acc.id, ev) for t, acc, ev in rows]
        what = T("forecast.what_period", span=span)
    else:
        rows_all = await all_payments(ctx, HISTORY_FROM, ctx.today)
        monthly = monthly_due(rows_all, ctx.today)
    if args.mode != "repeat_period" and monthly:
        # история длинная: ежемесячные платежи узнаём по трём прошлым месяцам, срок каждого — то же число этого месяца
        planned = [(t, acc.id, ev) for t, acc, ev, _due in monthly]
        due_dates = {t.id: due for t, _acc, _ev, due in monthly}
        what = T("forecast.what_monthly", month=MONTH_NAMES[ctx.today.month - 1])
        assume(result, "monthly")
    elif args.mode != "repeat_period":
        by_payee: dict[str, list] = {}
        for t, acc, _ in rows_all:  # noqa: B007
            by_payee.setdefault(t.counterparty_id or t.counterparty_name, []).append((t, acc, _))
        regular = [items for items in by_payee.values() if len(items) > 1]
        # не среднее: у каждого повторяющегося получателя берём сумму его последнего платежа
        planned = [(items[0][0], items[0][1].id, items[0][2]) for items in regular]
        what = T("forecast.what_regular")
        assume(result, "regular")
    # «если заплачу только аренду, налоги и взносы» — в расчёте только они (С6); остальное названо строкой «не вошли»
    dropped = [p for p in planned if not work.fits(conds, p[0].purpose, p[0].counterparty_name)]
    planned = [p for p in planned if p not in dropped]
    pend = Pending(docs, conds)
    # документ на подпись тому же получателю на ту же сумму — это и есть ожидаемый платёж: дважды не считаем
    planned = [p for p in planned if not any(d.payee is not None and d.payee.name == p[0].counterparty_name
                                             and d.amount == p[0].amount for d in pend.counted)]  # fmt: skip
    if not planned and not pend.counted:
        key = "forecast.nothing_period" if args.mode == "repeat_period" else "forecast.nothing_regular"
        result.summary_lines = [T(key), T("forecast.balance_only", balance=format_money(balance)), *pend.lines(conds)]
        gap(result, "no_income")
        return result
    pay_ids = [
        ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())), t.amount,
                        t.currency, step=step, event=ev).id
        for t, _acc, ev in planned
    ]  # fmt: skip
    payments = q(sum((t.amount for t, _, _ in planned), Z))
    if conds:
        result.assumptions.append(Assumption(kind="other", text=T("track.forecast.assume_only", what=_cond_words(conds))))
    rest = q(balance + (top or Z) - payments)
    f_bal = ctx.facts.money(T("label.total"), balance, step=step, event=None, source="calc", derived_from=balance_ids,
                            formula=" + ".join(balance_ids))  # fmt: skip
    f_pay = ctx.facts.money(T("label.planned"), payments, step=step, event=None, source="calc", derived_from=pay_ids,
                            formula=" + ".join(pay_ids) or "0")  # fmt: skip
    f_cnt = ctx.facts.count(T("label.payments_count"), len(planned), step=step, event=None, source="calc")
    f_top = ctx.facts.money(T("label.topup"), top, step=step, event=None, source="user") if top else None
    plus = f" + {f_top.id}" if f_top else ""
    f_rest = ctx.facts.money(T("label.rest"), rest, step=step, event=None, source="calc",
                             derived_from=[f_bal.id, f_pay.id, *([f_top.id] if f_top else [])],
                             formula=f"{f_bal.id}{plus} − {f_pay.id}")  # fmt: skip
    result.fact_ids += [*balance_ids, f_bal.id, f_pay.id, f_cnt.id, f_rest.id, *([f_top.id] if f_top else [])]
    headline = f_rest
    money = {"balance": format_money(balance), "payments": format_money(payments), "count": f_cnt.value, "what": what}
    if top:
        key = "forecast.topup_enough" if rest >= 0 else "forecast.topup_short"
        lines = [T(key, topup=format_money(top), rest=format_money(rest), lack=format_money(-rest))]
        lines.append(T("forecast.topup_formula", balance=money["balance"], topup=format_money(top),
                       payments=money["payments"], rest=format_money(rest)))  # fmt: skip
    elif rest >= 0:
        lines = [T("forecast.enough", rest=format_money(rest), **money)]
    else:
        lines = [T("forecast.short", lack=format_money(-rest), **money)]
    if not top:
        lines.append(T("forecast.formula", balance=money["balance"], payments=money["payments"], rest=format_money(rest)))
    if pend.counted:
        # документы на подписи и в обработке — тоже предстоящие списания (С6, сценарий 7): итог с ними — отдельной строкой
        doc_ids = [ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount,
                                   d.currency, step=step, event=docs_ev).id for d in pend.counted]  # fmt: skip
        docs_sum = q(sum((d.amount for d in pend.counted), Z))
        f_docs = ctx.facts.money(T("track.forecast.docs_label"), docs_sum, step=step, event=None, source="calc",
                                 derived_from=doc_ids, formula=" + ".join(doc_ids))  # fmt: skip
        after = q(rest - docs_sum)
        f_after = ctx.facts.money(T("track.forecast.rest_label"), after, step=step, event=None, source="calc",
                                  derived_from=[f_rest.id, f_docs.id], formula=f"{f_rest.id} − {f_docs.id}")  # fmt: skip
        result.fact_ids += [*doc_ids, f_docs.id, f_after.id]
        headline = f_after
        key = "track.forecast.with_docs" if after >= 0 else "track.forecast.with_docs_short"
        lines.append(T(key, docs=format_money(docs_sum), rest=format_money(after), lack=format_money(-after)))
    if conds:
        lines.append(T("track.forecast.only", what=_cond_words(conds)))
    if due_dates and planned:
        items = "; ".join(T("forecast.monthly_item", date=format_date(due_dates[t.id])[:5], counterparty=t.counterparty_name,
                            amount=format_money(t.amount)) for t, _, _ in planned[:MAX_ROWS])  # fmt: skip
        lines.append(T("forecast.monthly_list", items=items))
    elif args.mode == "regular" and planned:
        names = "; ".join(f"{t.counterparty_name} — {format_money(t.amount)}" for t, _, _ in planned[:MAX_ROWS])
        lines.append(T("forecast.regular_list", items=names))
    if dropped:
        lines.append(T("track.forecast.regular_out", items="; ".join(f"{t.counterparty_name} — {format_money(t.amount)}"
                                                                     for t, _, _ in dropped[:MAX_ROWS]), what=_cond_words(conds)))  # fmt: skip
    worst = min(rest, after) if pend.counted else rest
    if worst < 0:
        lines[1:1] = await credit_hint(ctx, result, -worst)  # сразу под итогом: видно и в свёрнутом ответе
    lines += pend.lines(conds)
    if len(have) > 1:
        # несколько счетов: хватает ли на каждом счёте, с которого шли платежи
        for p in found:
            if p.balance is None:
                continue
            need = q(sum((t.amount for t, acc_id, _ in planned if acc_id == p.acc.id), Z))
            left = q(p.balance - need)
            key = "forecast.account" if left >= 0 else "forecast.account_short"
            lines.append(T(key, acc=p.name, balance=format_money(p.balance), payments=format_money(need),
                           rest=format_money(left), lack=format_money(-left)))  # fmt: skip
            on = pend.on(p.acc.id)
            if on > 0 and left - on < 0 <= left:
                # с документами в работе на этом счёте денег не хватит — сказать прямо
                lines.append(T("track.forecast.account_docs_short", acc=p.name, docs=format_money(on), lack=format_money(on - left)))
    lines += await income_lines(ctx, result, docs_seen=pend.any)
    result.summary_lines = lines
    result.keep_lines = len(lines)
    result.brief = lines[0]
    result.view = ResponseView(headline_fact_id=headline.id, headline_label=headline.label)
    return result


async def credit_hint(ctx: OpContext, result: OpResult, lack: Decimal) -> list[str]:
    """Денег не хватает — предложение банка под недостающую сумму: кредит с самой низкой ставкой, в который она
    укладывается (чем больше сумма, тем ниже ставка). Заявку не готовим — только говорим, что можно."""
    try:
        offers, ev = await ctx.gw.tracked("list_credit_offers")
    except Exception:  # noqa: BLE001 — нет предложений — нет и подсказки; расчёт от этого не меняется
        return []
    fits = [o for o in offers if o.kind == "credit" and (o.min_amount or 0) <= lack <= o.limit]
    if not fits:
        bigger = sorted((o for o in offers if o.kind == "credit" and lack < (o.min_amount or 0)), key=lambda o: o.min_amount or 0)
        fits = bigger[:1]
    if not fits:
        return []
    o = min(fits, key=lambda o: o.rate_percent)
    step = ctx.step_id
    f_min = ctx.facts.money(T("label.credit_min"), o.min_amount or Z, o.currency, step=step, event=ev)
    f_lim = ctx.facts.money(T("label.credit_limit"), o.limit, o.currency, step=step, event=ev)
    f_rate = ctx.facts.text(T("label.credit_rate"), str(o.rate_percent).replace(".", ","), step=step, event=ev, raw=str(o.rate_percent))
    result.fact_ids += [f_min.id, f_lim.id, f_rate.id]
    return [T("forecast.credit_hint", offer=o.title, min=format_money(o.min_amount or Z), limit=format_money(o.limit),
              rate=str(o.rate_percent).replace(".", ","))]  # fmt: skip


async def regular_due(ctx: OpContext) -> list[tuple[Any, Any, date | None]]:
    """Регулярные платежи, которым ещё предстоит уйти: ежемесячные — со сроком, иначе повторявшиеся — без срока."""
    rows = await all_payments(ctx, HISTORY_FROM, ctx.today)
    monthly = monthly_due(rows, ctx.today)
    if monthly:
        return [(t, ev, due) for t, _acc, ev, due in monthly]
    by_payee: dict[str, list] = {}
    for t, _acc, ev in rows:
        by_payee.setdefault(t.counterparty_id or t.counterparty_name, []).append((t, ev))
    return [(items[0][0], items[0][1], None) for items in by_payee.values() if len(items) > 1]


async def _upcoming(ctx: OpContext, result: OpResult) -> OpResult:
    """«Сколько регулярных платежей в декабре?» — кому, сколько, когда и итог."""
    step = ctx.step_id
    due = await regular_due(ctx)
    if not due:
        result.summary_lines = [T("plan.upcoming_none")]
        result.brief = result.summary_lines[0]
        return result
    ids = [ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())), t.amount, t.currency,
                           step=step, event=ev).id for t, ev, _ in due]  # fmt: skip
    total = ctx.facts.money(T("label.planned"), q(sum((t.amount for t, _, _ in due), Z)), step=step, event=None, source="calc",
                            derived_from=ids, formula=" + ".join(ids))  # fmt: skip
    count = ctx.facts.count(T("label.payments_count"), len(due), step=step, event=None, source="calc")
    result.fact_ids += [*ids, total.id, count.id]
    dated = all(d is not None for _, _, d in due)
    amount = format_money(q(sum((t.amount for t, _, _ in due), Z)))
    head = (T("plan.upcoming", month=MONTH_NAMES[ctx.today.month - 1], count=count.value, total=amount) if dated
            else T("plan.upcoming_guess", count=count.value, total=amount))  # fmt: skip
    body = [T("plan.upcoming_item", date=format_date(d)[:5], counterparty=t.counterparty_name, amount=format_money(t.amount)) if d is not None
            else T("plan.upcoming_item_nodate", counterparty=t.counterparty_name, amount=format_money(t.amount)) for t, _, d in due[:MAX_ROWS]]  # fmt: skip
    assume(result, "monthly" if dated else "regular")
    result.summary_lines, result.brief, result.keep_lines = [head, *body], head, len(body) + 1
    return result


async def _plan(ctx: OpContext, result: OpResult, args: ForecastInput, balance: Decimal, balance_ids: list[str],
                pend: Pending | None = None, docs_ev: str | None = None) -> OpResult:  # fmt: skip
    """«Трачу 100–500 в день, 98 раз, аренда 1000 — хватит?»: каждое число человека в расчёте. Лучший и худший случай, точка
    безубыточности; арифметика — в Decimal, у каждого итога формула. Известные списания (ежемесячные платежи и документы
    на подписи и в обработке) названы поимённо — откуда взялось вычитаемое, видно в ответе (team150, q069)."""
    step = ctx.step_id
    times = args.times or 1
    low, high = parse_amount(args.per_low or "0") or Z, parse_amount(args.per_high or args.per_low or "0") or Z
    extra = (parse_amount(args.extra) or Z) if args.extra else Z
    due = await regular_due(ctx)
    docs = list(pend.counted) if pend is not None else []
    ids = [ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())), t.amount, t.currency,
                           step=step, event=ev).id for t, ev, _ in due]  # fmt: skip
    regular = q(sum((t.amount for t, _, _ in due), Z))
    f_bal = ctx.facts.money(T("label.total"), balance, step=step, event=None, source="calc", derived_from=balance_ids, formula=" + ".join(balance_ids))
    f_reg = ctx.facts.money(T("label.planned"), regular, step=step, event=None, source="calc", derived_from=ids, formula=" + ".join(ids) or "0")
    f_extra = ctx.facts.money(T("label.payment_amount"), extra, step=step, event=None, source="user")
    f_times = ctx.facts.count(T("plan.label_plan"), times, step=step, event=None, source="user")
    result.fact_ids += [f_bal.id, f_reg.id, f_extra.id, f_times.id]
    free = balance - regular - extra
    lines: list[str] = []
    rests: list[Decimal] = []
    for per in (low, high) if high != low else (low,):
        rest = q(free - per * times)
        rests.append(rest)
        f_per = ctx.facts.money(T("plan.label_plan"), per, step=step, event=None, source="user")
        ctx.facts.money(T("label.rest" if rest >= 0 else "label.lack"), abs(rest), step=step, event=None, source="calc",
                        derived_from=[f_bal.id, f_reg.id, f_extra.id, f_per.id, f_times.id],
                        formula=f"{f_bal.id} − {f_reg.id} − {f_extra.id} − {f_per.id} × {f_times.id}")  # fmt: skip
        lines.append(T("plan.best" if rest >= 0 else "plan.best_short", per=format_money(per), balance=format_money(balance), regular=format_money(regular),
                       extra=format_money(extra), times=f_times.value, rest=format_money(rest), lack=format_money(-rest)))  # fmt: skip
    if free > 0:
        even = q(free / times)
        ctx.facts.money(T("plan.label_plan"), even, step=step, event=None, source="calc", derived_from=[f_bal.id, f_reg.id, f_extra.id, f_times.id],
                        formula=f"({f_bal.id} − {f_reg.id} − {f_extra.id}) / {f_times.id}")  # fmt: skip
        lines.append(T("plan.even", even=format_money(even)))
    else:
        lines.append(T("plan.never"))
    # из чего вычитаемое «регулярные»: поимённо — иначе число выглядит взятым ниоткуда
    known = [T("forecast.monthly_item", date=format_date(d)[:5] if d is not None else "—", counterparty=t.counterparty_name,
               amount=format_money(t.amount)) for t, _, d in due[:MAX_ROWS]]  # fmt: skip
    if known:
        lines.append(T("track.forecast.known", total=format_money(regular), items="; ".join(known)))
    if docs:
        # документы на подписи и в обработке — тоже спишутся: в расчёте трат их нет, но сказать о них нужно (С6)
        for d in docs:
            ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount, d.currency,
                            step=step, event=docs_ev)  # fmt: skip
        lines.append(T("track.forecast.plan_docs", docs=format_money(q(sum((d.amount for d in docs), Z))),
                       items="; ".join(_doc_line(d) for d in docs)))  # fmt: skip
    # перевод уходит с одного счёта: больше, чем на любом из них, одним платежом не уйдёт
    biggest = max(high, low)
    own = [p for p in await purses(ctx) if p.listed and p.balance is not None]
    if len(own) > 1 and own and biggest > max(p.balance for p in own):
        lines.append(T("track.forecast.per_account", per=format_money(biggest),
                       items="; ".join(f"{p.name} — {format_money(p.balance)}" for p in own)))  # fmt: skip
    best, worst = rests[0], rests[-1]
    if worst >= 0:
        head = T("plan.head_ok", rest=format_money(worst))
    elif best >= 0:
        head = T("plan.head_mixed", rest=format_money(best), lack=format_money(-worst))
    else:
        head = T("plan.head_bad", lack=format_money(-best))
    per_text = format_money(low) if high == low else f"{format_money(low)}–{format_money(high)}"
    result.assumptions.append(Assumption(kind="other", text=T("plan.assume", times=f_times.value, per=per_text, extra=format_money(extra),
                                                              name=args.extra_name or T("plan.extra_name"), regular=format_money(regular))))  # fmt: skip
    if pend is not None and pend.any:
        result.assumptions.append(Assumption(kind="other", text=T("track.forecast.gap_fees")))
    else:
        gap(result, "no_fees")
    result.summary_lines, result.brief, result.keep_lines = [head, *lines], head, len(lines) + 1
    return result


async def _one_payment(ctx: OpContext, result: OpResult, own: list, amount: Decimal, pend: Pending | None = None,
                       docs_ev: str | None = None) -> OpResult:  # fmt: skip
    """«Хватит ли на платёж 5 000?» — по каждому счёту отдельно: платёж уходит с одного счёта, а не со всех сразу. Документы,
    которые с этого счёта ещё спишутся (ждут подписи или приняты банком), вычитаются: иначе «хватит» — неправда (q065–q067)."""
    step = ctx.step_id
    if not own:
        result.summary_lines = [T("forecast.balance_unknown")]
        return result
    pend = pend or Pending([], [])

    def free(p: Any) -> Decimal:
        return q(p.balance - pend.on(p.acc.id))

    f_amt = ctx.facts.money(T("label.payment_amount"), amount, step=step, event=None, source="user")
    if all(free(p) < amount for p in own) and len(own) > 1:
        return await _all_accounts(ctx, result, own, amount, f_amt, pend, docs_ev)
    best = next((p for p in own if free(p) >= amount), None) or max(own, key=free)
    held = [d for d in pend.counted if d.payer is not None and d.payer.account_id == best.acc.id]
    f_bal = ctx.facts.money(T("label.balance", acc=best.name), best.balance, step=step, event=best.event)
    doc_ids = [ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount, d.currency,
                               step=step, event=docs_ev).id for d in held]  # fmt: skip
    docs_sum = q(sum((d.amount for d in held), Z))
    rest = q(best.balance - docs_sum - amount)
    if held:
        f_docs = ctx.facts.money(T("label.planned"), docs_sum, step=step, event=None, source="calc", derived_from=doc_ids,
                                 formula=" + ".join(doc_ids))  # fmt: skip
        parts = [f_bal.id, f_docs.id, f_amt.id]
        formula = f"{f_bal.id} − {f_docs.id} − {f_amt.id}" if rest >= 0 else f"{f_amt.id} + {f_docs.id} − {f_bal.id}"
        result.fact_ids += [*doc_ids, f_docs.id]
    else:
        parts = [f_bal.id, f_amt.id]
        formula = f"{f_bal.id} − {f_amt.id}" if rest >= 0 else f"{f_amt.id} − {f_bal.id}"
    f_rest = ctx.facts.money(T("label.rest" if rest >= 0 else "label.lack"), abs(rest), step=step, event=None,
                             source="calc", derived_from=parts, formula=formula)  # fmt: skip
    result.fact_ids += [f_amt.id, f_bal.id, f_rest.id]
    values = {"acc": best.name, "balance": format_money(best.balance), "amount": format_money(amount),
              "docs": format_money(docs_sum)}  # fmt: skip
    if held:
        key = "track.forecast.one_enough" if rest >= 0 else "track.forecast.one_short"
    else:
        key = "forecast.one_enough" if rest >= 0 else "forecast.one_short"
    lines = [T(key, rest=format_money(rest), lack=format_money(-rest), **values)]
    for p in own:
        if p is not best:
            on = pend.on(p.acc.id)
            if on > 0:
                lines.append(T("track.forecast.other_account", acc=p.name, balance=format_money(p.balance), docs=format_money(on)))
            else:
                lines.append(T("forecast.other_account", acc=p.name, balance=format_money(p.balance)))
    lines += pend.lines([])
    lines += await income_lines(ctx, result, docs_seen=pend.any)
    result.summary_lines = lines
    result.keep_lines = len(lines)
    result.brief = lines[0]
    return result


async def _all_accounts(ctx: OpContext, result: OpResult, own: list, amount: Decimal, f_amt: Any, pend: Pending,
                       docs_ev: str | None) -> OpResult:  # fmt: skip
    """Ни на одном счёте нет столько: сколько не хватит по всем счетам вместе, с документами в работе — отдельной строкой,
    и что одним платежом с одного счёта такая сумма не уйдёт (q066, q069)."""
    step = ctx.step_id
    bal_ids = [ctx.facts.money(T("label.balance", acc=p.name), p.balance, step=step, event=p.event).id for p in own]
    total = q(sum((p.balance for p in own), Z))
    f_total = ctx.facts.money(T("label.total"), total, step=step, event=None, source="calc", derived_from=bal_ids,
                              formula=" + ".join(bal_ids))  # fmt: skip
    rest = q(total - amount)
    f_rest = ctx.facts.money(T("label.rest" if rest >= 0 else "label.lack"), abs(rest), step=step, event=None, source="calc",
                             derived_from=[f_total.id, f_amt.id],
                             formula=f"{f_total.id} − {f_amt.id}" if rest >= 0 else f"{f_amt.id} − {f_total.id}")  # fmt: skip
    result.fact_ids += [*bal_ids, f_total.id, f_amt.id, f_rest.id]
    key = "track.forecast.all_enough" if rest >= 0 else "track.forecast.all_short"
    lines = [T(key, total=format_money(total), amount=format_money(amount), rest=format_money(rest), lack=format_money(-rest))]
    if pend.counted:
        doc_ids = [ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount, d.currency,
                                   step=step, event=docs_ev).id for d in pend.counted]  # fmt: skip
        docs_sum = q(sum((d.amount for d in pend.counted), Z))
        f_docs = ctx.facts.money(T("track.forecast.docs_label"), docs_sum, step=step, event=None, source="calc",
                                 derived_from=doc_ids, formula=" + ".join(doc_ids))  # fmt: skip
        after = q(rest - docs_sum)
        ctx.facts.money(T("track.forecast.rest_label"), abs(after), step=step, event=None, source="calc",
                        derived_from=[f_rest.id, f_docs.id], formula=f"{f_rest.id} − {f_docs.id}")  # fmt: skip
        key = "track.forecast.with_docs" if after >= 0 else "track.forecast.with_docs_short"
        lines.append(T(key, docs=format_money(docs_sum), rest=format_money(after), lack=format_money(-after)))
    lines.append(T("track.forecast.per_account", per=format_money(amount), items="; ".join(f"{p.name} — {format_money(p.balance)}" for p in own)))
    if rest < 0:
        lines[1:1] = await credit_hint(ctx, result, -rest)  # сразу под итогом: видно и в свёрнутом ответе
    lines += pend.lines([])
    lines += await income_lines(ctx, result, docs_seen=pend.any)
    result.summary_lines, result.keep_lines, result.brief = lines, len(lines), lines[0]
    result.view = ResponseView(headline_fact_id=f_rest.id, headline_label=f_rest.label)
    return result


FORECAST = Operation(
    name="tz_forecast",
    catalog_no=55,
    risk=RiskClass.READ,
    input_model=ForecastInput,
    handler=tz_forecast,
    description_for_model="Хватит ли денег: остаток минус известные списания (платежи периода или регулярные платежи).",
    section="accounts",
    example="Хватит ли денег, если повторить все ноябрьские платежи?",
)

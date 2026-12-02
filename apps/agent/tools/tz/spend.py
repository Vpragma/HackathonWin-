"""Отчёт о тратах банка из ТЗ: по всем счетам (или по названным), за названный период, по получателям и назначению.

Категорий в данных банка нет — их помощник не выдумывает. Данные начинаются позже, чем спросили, — так и сказано.

Режимы по разбору просьбы (запись 02.12 11:45, п. 4.1; C1): поступления (`direction=in`), «кому ушло больше всего»
(`mode=top`), сравнение двух периодов (`mode=compare`), задвоенные платежи (`mode=duplicates`), список поступлений
(`mode=list`). Деньги — в Decimal, каждое число ответа — факт хода с формулой.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import (
    HISTORY_FROM,
    T,
    Z,
    all_payments,
    doc_no,
    gap,
    incoming,
    no_account_line,
    own_of,
    purses,
    resolve_payee,
    tail,
)
from apps.common.agent_response import ResponseView
from apps.common.money import format_date, format_money, q
from apps.common.operations import RiskClass

MAX_PAYEES = 8
MAX_ROWS = 8
DUP_DAYS = 7  # задвоение: та же сумма тому же получателю в пределах недели
NAME = "tz_spending"


class SpendingInput(OpInput):
    period: str | None = Field(default=None, max_length=60, description="Период словами: «в ноябре». Не назван — вся история")
    date_from: date | None = Field(default=None, description="Начало периода, если названо датой")
    date_to: date | None = Field(default=None, description="Конец периода, если назван датой")
    account_id: str | None = Field(default=None, max_length=64, description="Один счёт, если человек его назвал; иначе все")
    accounts: list[str] = Field(default_factory=list, max_length=4, description="Последние 4 цифры названных счетов; пусто — все счета")
    each_account: bool = Field(default=False, description="По каждому счёту отдельно и итог")
    by: Literal["account", "payee"] = Field(default="account", description="payee — подробно по получателям и назначению")
    direction: Literal["out", "in", "both"] = Field(default="out", description="out — траты; in — поступления; both — и то и другое")
    mode: Literal["total", "top", "compare", "duplicates", "list"] = Field(
        default="total",
        description="total — сколько потрачено; top — кому ушло больше всего; compare — сравнить с периодом then_from–then_to; "
        "duplicates — нет ли задвоенных платежей; list — список поступлений",
    )
    then_from: date | None = Field(default=None, description="compare: начало второго периода")
    then_to: date | None = Field(default=None, description="compare: конец второго периода")
    counterparty_id: str | None = Field(default=None, max_length=64, description="duplicates: только этот получатель")
    query: str | None = Field(default=None, max_length=80, description="duplicates: получатель словами человека")


def _span(ctx: OpContext, args: SpendingInput) -> tuple[date, date]:
    if args.date_from or args.date_to:
        start = args.date_from or args.date_to
        end = args.date_to or args.date_from
        return start, end  # type: ignore[return-value]
    if args.period:
        span = resolve_period(args.period, ctx.today)
        return span.date_from, span.date_to
    return HISTORY_FROM, ctx.today


def _span_text(start: date, end: date, first: date | None, today: date) -> str:
    if start == HISTORY_FROM:
        return T("spend.span", date_from=format_date(first or today), date_to=format_date(end))
    return T("spend.span", date_from=format_date(start), date_to=format_date(end))


def _place(chosen: list[Any], *, coming: bool = False) -> str:
    if not chosen:
        return T("answer.in_place_all") if coming else T("spend.place_all")
    names = ", ".join(p.name for p in chosen)
    if len(chosen) == 1:
        return T("answer.in_place_one", acc=names) if coming else T("spend.place_one", acc=names)
    return T("answer.in_place_some", accs=names) if coming else T("answer.place_some", accs=names)


def _period_facts(ctx: OpContext, result: OpResult, start: date, end: date) -> None:
    """Даты периода — фактами: проверщик ответа сверяет каждую дату текста с фактами хода."""
    if start == HISTORY_FROM:
        return
    for label, value in ((T("answer.label_from"), start), (T("answer.label_to"), end)):
        result.fact_ids.append(ctx.facts.date(label, value, step=ctx.step_id, event=None, source="calc").id)


async def tz_spending(ctx: OpContext, args: SpendingInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    found = [p for p in await purses(ctx)]
    if not found:
        result.summary_lines = [T("money.no_accounts")]
        gap(result, "no_accounts")
        return result
    chosen, missing = own_of(found, args.accounts, args.account_id)
    if missing:
        line = no_account_line(found, missing)
        result.summary_lines, result.brief, result.keep_lines = [line], line, 1
        return result
    if chosen and {p.acc.id for p in chosen} >= {p.acc.id for p in found if p.listed} and len(chosen) > 1:
        chosen = []  # названы все счета — это «по всем счетам»
    start, end = _span(ctx, args)
    if args.mode == "compare":
        return await _compare(ctx, args, result, chosen, start, end)
    if args.mode == "duplicates":
        return await _duplicates(ctx, args, result, chosen, start, end)
    if args.direction == "in" or args.mode == "list":
        return await _income(ctx, result, chosen, start, end)
    if args.direction == "both":
        out = await _spent(ctx, args, OpResult(summary_key="answer", keep_template=True), chosen, start, end)
        came = await _income(ctx, OpResult(summary_key="answer", keep_template=True), chosen, start, end)
        result.summary_lines = [*out.summary_lines, *came.summary_lines]
        result.fact_ids = [*out.fact_ids, *came.fact_ids]
        result.assumptions = [*out.assumptions, *came.assumptions]
        result.brief, result.keep_lines = out.brief, len(result.summary_lines)
        return result
    if args.mode == "top":
        return await _top(ctx, result, chosen, start, end)
    return await _spent(ctx, args, result, chosen, start, end)


async def _rows(ctx: OpContext, chosen: list[Any], start: date, end: date) -> tuple[list[Any], date | None]:
    every = await all_payments(ctx, HISTORY_FROM, ctx.today)
    first = min((t.booked_at.date() for t, _, _ in every), default=None)
    rows = [r for r in every if start <= r[0].booked_at.date() <= end]
    if chosen:
        ids = {p.acc.id for p in chosen}
        rows = [r for r in rows if r[1].id in ids]
    return rows, first


async def _spent(ctx: OpContext, args: SpendingInput, result: OpResult, chosen: list[Any], start: date, end: date) -> OpResult:
    step = ctx.step_id
    rows, first = await _rows(ctx, chosen, start, end)
    place = _place(chosen)
    span_text = _span_text(start, end, first, ctx.today)
    lines: list[str] = []
    late = first is not None and start != HISTORY_FROM and start < first
    _period_facts(ctx, result, start, end)
    if not rows:
        lines.append(T("spend.none", span=span_text, place=place))
        if late:
            lines.append(T("spend.starts", date=format_date(first)))  # type: ignore[arg-type]
        result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
        return result
    ids: list[str] = []
    for t, _a, ev in rows:
        ids.append(ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())),
                                   t.amount, t.currency, step=step, event=ev).id)  # fmt: skip
    total = q(sum((t.amount for t, _, _ in rows), Z))
    f_total = ctx.facts.money(T("label.planned"), total, step=step, event=None, source="calc", derived_from=ids, formula=" + ".join(ids))
    f_count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=None, source="calc")
    result.fact_ids += [*ids, f_total.id, f_count.id]

    def part(label: str, items: list[tuple[str, Decimal]]) -> Decimal:
        """Часть итога отдельным числом с формулой: каждое число в ответе объяснимо."""
        value = q(sum((a for _, a in items), Z))
        ctx.facts.money(label, value, step=step, event=None, source="calc", derived_from=[i for i, _ in items],
                        formula=" + ".join(i for i, _ in items))  # fmt: skip
        return value

    lines.append(T("spend.total", span=span_text, place=place, amount=format_money(total), count=f_count.value))
    if late:
        lines.append(T("spend.starts", date=format_date(first)))  # type: ignore[arg-type]
    if len(chosen) != 1 and args.by != "payee":
        by_acc: dict[str, list[tuple[str, Decimal]]] = {}
        names: dict[str, str] = {}
        for fid, (t, acc, _ev) in zip(ids, rows, strict=True):
            by_acc.setdefault(acc.id, []).append((fid, t.amount))
            names[acc.id] = tail(acc.iban)
        for acc_id, items in by_acc.items():
            lines.append(T("spend.account", acc=names[acc_id], amount=format_money(part(T("spend.label_account", acc=names[acc_id]), items))))
    if args.by == "payee":
        lines.append(T("spend.no_categories"))
    by_payee: dict[str, dict[str, Any]] = {}
    for fid, (t, _acc, _ev) in zip(ids, rows, strict=True):
        who = by_payee.setdefault(t.counterparty_id or t.counterparty_name, {"name": t.counterparty_name, "items": [], "why": []})
        who["items"].append((fid, t.amount))
        if t.purpose and t.purpose not in who["why"]:
            who["why"].append(t.purpose)
    ordered = sorted(by_payee.values(), key=lambda w: -sum((a for _, a in w["items"]), Z))
    for w in ordered[:MAX_PAYEES]:
        value = part(T("spend.label_payee", counterparty=w["name"]), w["items"])
        if args.by == "payee":
            why = "; ".join(x if len(x) <= 60 else x[:59].rstrip() + "…" for x in w["why"][:2])
            lines.append(T("spend.payee_why", counterparty=w["name"], amount=format_money(value), purpose=why))
        else:
            lines.append(T("spend.payee", counterparty=w["name"], amount=format_money(value)))
    if len(ordered) > MAX_PAYEES:
        lines.append(T("spend.more", count=str(len(ordered) - MAX_PAYEES)))
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=f_total.id)
    return result


async def _income(ctx: OpContext, result: OpResult, chosen: list[Any], start: date, end: date) -> OpResult:
    """«Сколько пришло?», «входящие поступления в ноябре»: поступления на счета клиента — итог, по счетам, строками."""
    step = ctx.step_id
    every = await incoming(ctx, HISTORY_FROM, ctx.today)
    first = min((t.booked_at.date() for t, _, _ in every), default=None)
    rows = [r for r in every if start <= r[0].booked_at.date() <= end]
    if chosen:
        ids_ = {p.acc.id for p in chosen}
        rows = [r for r in rows if r[1].id in ids_]
    place = _place(chosen, coming=True)
    span_text = _span_text(start, end, first, ctx.today)
    _period_facts(ctx, result, start, end)
    if not rows:
        line = T("answer.income_none", span=span_text, place=place)
        result.summary_lines, result.brief, result.keep_lines = [line], line, 1
        if not every:
            gap(result, "no_income")
        return result
    ids: list[str] = []
    for t, _a, ev in rows:
        ids.append(ctx.facts.money(T("answer.label_receipt", number=doc_no(t), date=format_date(t.booked_at.date())), t.amount,
                                   t.currency, step=step, event=ev).id)  # fmt: skip
        result.fact_ids.append(ctx.facts.text(T("label.document"), doc_no(t), step=step, event=ev).id)
    total = q(sum((t.amount for t, _, _ in rows), Z))
    f_total = ctx.facts.money(T("answer.label_income"), total, step=step, event=None, source="calc", derived_from=ids, formula=" + ".join(ids))
    f_count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=None, source="calc")
    result.fact_ids += [*ids, f_total.id, f_count.id]
    lines = [T("answer.income_total", span=span_text, place=place, amount=format_money(total), count=f_count.value)]
    accounts = {acc.id: acc for _t, acc, _e in rows}
    if len(chosen) != 1 and len(accounts) > 1:
        for acc_id, acc in accounts.items():
            items = [(fid, t.amount) for fid, (t, a, _e) in zip(ids, rows, strict=True) if a.id == acc_id]
            value = q(sum((x for _, x in items), Z))
            ctx.facts.money(T("answer.label_income_account", acc=tail(acc.iban)), value, step=step, event=None, source="calc",
                            derived_from=[i for i, _ in items], formula=" + ".join(i for i, _ in items))  # fmt: skip
            lines.append(T("answer.income_account", acc=tail(acc.iban), amount=format_money(value)))
    for t, _acc, _ev in rows[:MAX_ROWS]:
        lines.append(T("answer.income_row", number=doc_no(t), date=format_date(t.booked_at.date()), acc=tail(_acc.iban),
                       amount=format_money(t.amount, t.currency), purpose=t.purpose or "—"))  # fmt: skip
    if len(rows) > MAX_ROWS:
        lines.append(T("answer.income_more", count=str(len(rows) - MAX_ROWS)))
    lines.append(T("answer.income_source"))
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=f_total.id)
    return result


async def _top(ctx: OpContext, result: OpResult, chosen: list[Any], start: date, end: date) -> OpResult:
    """«Кому ушло больше всего?» — получатель с наибольшей суммой за период (по всем названным счетам) и итог трат."""
    step = ctx.step_id
    rows, first = await _rows(ctx, chosen, start, end)
    place = _place(chosen)
    span_text = _span_text(start, end, first, ctx.today)
    _period_facts(ctx, result, start, end)
    if not rows:
        line = T("spend.none", span=span_text, place=place)
        result.summary_lines, result.brief, result.keep_lines = [line], line, 1
        return result
    ids: list[str] = []
    by_payee: dict[str, dict[str, Any]] = {}
    for t, _a, ev in rows:
        fid = ctx.facts.money(T("label.payment", number=t.document_id or "", date=format_date(t.booked_at.date())), t.amount,
                              t.currency, step=step, event=ev).id  # fmt: skip
        ids.append(fid)
        who = by_payee.setdefault(t.counterparty_id or t.counterparty_name, {"name": t.counterparty_name, "items": []})
        who["items"].append((fid, t.amount))
    total = q(sum((t.amount for t, _, _ in rows), Z))
    f_total = ctx.facts.money(T("label.planned"), total, step=step, event=None, source="calc", derived_from=ids, formula=" + ".join(ids))
    f_count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=None, source="calc")
    result.fact_ids += [*ids, f_total.id, f_count.id]
    ordered = sorted(by_payee.values(), key=lambda w: (-sum((a for _, a in w["items"]), Z), w["name"]))
    sums: list[tuple[str, Decimal]] = []
    for w in ordered:
        value = q(sum((a for _, a in w["items"]), Z))
        f = ctx.facts.money(T("answer.label_top", counterparty=w["name"]), value, step=step, event=None, source="calc",
                            derived_from=[i for i, _ in w["items"]], formula=" + ".join(i for i, _ in w["items"]))  # fmt: skip
        result.fact_ids.append(f.id)
        sums.append((w["name"], value))
    best = ordered[0]
    f_best_count = ctx.facts.count(T("label.payments_count"), len(best["items"]), step=step, event=None, source="calc")
    result.fact_ids.append(f_best_count.id)
    lines = [
        T("answer.top_head", span=span_text, place=place, counterparty=best["name"], amount=format_money(sums[0][1]), count=f_best_count.value),
        T("answer.top_total", span=span_text, place=place, amount=format_money(total), count=f_count.value),
    ]
    if len(sums) > 1:
        lines.append(T("answer.top_next", items="; ".join(f"{name} — {format_money(value)}" for name, value in sums[1:MAX_PAYEES])))
    if len(sums) > MAX_PAYEES:
        lines.append(T("spend.more", count=str(len(sums) - MAX_PAYEES)))
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    result.view = ResponseView(table_fact_ids=ids, total_fact_id=f_total.id)
    return result


def _pct(diff: Decimal, base: Decimal) -> Decimal:
    return (abs(diff) * Decimal(100) / base).quantize(Decimal("0.1"))


def _pct_text(value: Decimal) -> str:
    return f"{value:.1f}".replace(".", ",")


async def _compare(ctx: OpContext, args: SpendingInput, result: OpResult, chosen: list[Any], start: date, end: date) -> OpResult:
    """«Сравни траты в октябре и ноябре: на сколько процентов и из-за чего?» — две суммы, разница, процент и получатели,
    из-за которых разница; крупнейший платёж второго периода."""
    step = ctx.step_id
    then_from = args.then_from or args.then_to
    then_to = args.then_to or args.then_from
    if then_from is None or then_to is None:
        line = T("parse.period_invalid", said="второй период")
        result.summary_lines, result.brief, result.keep_lines = [line], line, 1
        return result
    coming = args.direction == "in"
    place = _place(chosen, coming=coming)
    periods = []
    for a, b in ((start, end), (then_from, then_to)):
        if coming:
            every = await incoming(ctx, HISTORY_FROM, ctx.today)
            rows = [r for r in every if a <= r[0].booked_at.date() <= b]
            if chosen:
                ids_ = {p.acc.id for p in chosen}
                rows = [r for r in rows if r[1].id in ids_]
        else:
            rows, _first = await _rows(ctx, chosen, a, b)
        _period_facts(ctx, result, a, b)
        ids = [ctx.facts.money(T("label.payment", number=doc_no(t), date=format_date(t.booked_at.date())), t.amount, t.currency,
                               step=step, event=ev).id for t, _acc, ev in rows]  # fmt: skip
        value = q(sum((t.amount for t, _, _ in rows), Z))
        label = T("answer.label_sum_a") if not periods else T("answer.label_sum_b")
        f_sum = ctx.facts.money(label, value, step=step, event=None, source="calc", derived_from=ids, formula=" + ".join(ids) or "0")
        f_cnt = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=None, source="calc")
        result.fact_ids += [*ids, f_sum.id, f_cnt.id]
        periods.append({"rows": rows, "ids": ids, "sum": value, "fact": f_sum, "count": f_cnt, "span": T("spend.span", date_from=format_date(a), date_to=format_date(b))})
    first, second = periods
    head = "answer.compare_head_in" if coming else "answer.compare_head"
    lines = [T(head, place=place, span_a=first["span"], amount_a=format_money(first["sum"]), count_a=first["count"].value,
               span_b=second["span"], amount_b=format_money(second["sum"]), count_b=second["count"].value)]  # fmt: skip
    diff = q(second["sum"] - first["sum"])
    f_diff = ctx.facts.money(T("answer.label_diff"), abs(diff), step=step, event=None, source="calc",
                             derived_from=[second["fact"].id, first["fact"].id], formula=f"{second['fact'].id} − {first['fact'].id}")  # fmt: skip
    result.fact_ids.append(f_diff.id)
    if diff == 0:
        lines.append(T("answer.compare_same"))
    elif first["sum"] == 0:
        lines.append(T("answer.compare_zero", diff=format_money(abs(diff))))
    else:
        pct = _pct(diff, first["sum"])
        f_pct = ctx.facts._add(label=T("answer.label_pct"), value=_pct_text(pct), raw=f"{pct}", unit="%", kind="percent", source="calc",
                               source_step_id=step, source_event_id=None, derived_from=[f_diff.id, first["fact"].id],
                               formula=f"{f_diff.id} / {first['fact'].id} × 100")  # fmt: skip
        result.fact_ids.append(f_pct.id)
        lines.append(T("answer.compare_more" if diff > 0 else "answer.compare_less", diff=format_money(abs(diff)), pct=_pct_text(pct)))
    # из-за чего: получатели с наибольшей разницей сумм — в ту же сторону, что и общая разница
    by_payee: dict[str, dict[str, Any]] = {}
    for k, per in enumerate(periods):
        for (t, _acc, _ev), fid in zip(per["rows"], per["ids"], strict=True):
            who = by_payee.setdefault(t.counterparty_id or t.counterparty_name, {"name": t.counterparty_name, "a": [], "b": []})
            who["ab"[k]].append((fid, t.amount))
    moves = []
    for w in by_payee.values():
        a_sum, b_sum = q(sum((x for _, x in w["a"]), Z)), q(sum((x for _, x in w["b"]), Z))
        delta = q(b_sum - a_sum)
        if delta != 0 and (delta > 0) == (diff > 0):
            moves.append((abs(delta), w, a_sum, b_sum, delta))
    moves.sort(key=lambda m: (-m[0], m[1]["name"]))
    items = []
    for size, w, a_sum, b_sum, delta in moves[:3]:
        refs = [i for i, _ in w["b"]] + [i for i, _ in w["a"]]
        ctx.facts.money(T("answer.label_payee_diff", counterparty=w["name"]), size, step=step, event=None, source="calc",
                        derived_from=refs, formula=" + ".join(i for i, _ in w["b"]) + (" − (" + " + ".join(i for i, _ in w["a"]) + ")" if w["a"] else ""))  # fmt: skip
        for label, value in (("a", a_sum), ("b", b_sum)):
            ctx.facts.money(T("spend.label_payee", counterparty=w["name"]), value, step=step, event=None, source="calc",
                            derived_from=[i for i, _ in w[label]], formula=" + ".join(i for i, _ in w[label]) or "0")  # fmt: skip
        items.append(T("answer.compare_item", counterparty=w["name"], sign="+" if delta > 0 else "−", diff=format_money(size),
                       amount_a=format_money(a_sum), amount_b=format_money(b_sum)))  # fmt: skip
    if items:
        lines.append(T("answer.compare_why", items="; ".join(items)))
    if second["rows"] and not coming:
        t, _acc, _ev = max(second["rows"], key=lambda r: r[0].amount)
        lines.append(T("answer.compare_biggest", span=second["span"], counterparty=t.counterparty_name, amount=format_money(t.amount, t.currency),
                       date=format_date(t.booked_at.date()), purpose=t.purpose or "—"))  # fmt: skip
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    return result


def _status_word(doc: Any) -> str:
    status = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()
    note = str(doc.details.get("bank_note") or "").strip()
    if doc.status.value == "REJECTED" and note:
        return f"{status} ({note.rstrip('.')})"
    if note and doc.status.value in ("ACCEPTED", "SIGNED"):
        return f"{status}, {note[:1].lower() + note[1:].rstrip('.')}"
    return status


async def _duplicates(ctx: OpContext, args: SpendingInput, result: OpResult, chosen: list[Any], start: date, end: date) -> OpResult:
    """«Нет ли задвоенных платежей?» — по всем получателям, всем статусам (исполненные, отклонённые, приостановленные):
    одинаковая сумма одному получателю в пределах недели. Что с деньгами — по статусам документов."""
    step = ctx.step_id
    docs, ev = await ctx.gw.tracked("list_documents", limit=500)
    docs = [d for d in docs if d.payee is not None and d.amount is not None and d.status.value not in ("CANCELLED", "EXPIRED", "DRAFT")]
    if start != HISTORY_FROM:
        docs = [d for d in docs if start <= d.created_at.date() <= end]
    if chosen:
        ids_ = {p.acc.id for p in chosen}
        docs = [d for d in docs if d.payer is not None and d.payer.account_id in ids_]
    who = None
    if args.counterparty_id or args.query:
        cp = await resolve_payee(ctx, NAME, args.counterparty_id, args.query, args.model_dump(exclude_none=True, mode="json"))
        if isinstance(cp, OpResult):
            return cp
        who = cp
        head = cp.id.split("~", 1)[0]
        docs = [d for d in docs if d.payee.id.split("~", 1)[0] == head or (cp.unp and d.payee.unp == cp.unp)]
    groups: dict[tuple[str, Decimal], list[Any]] = {}
    for d in docs:
        key = (d.payee.unp or d.payee.name, d.amount)
        groups.setdefault(key, []).append(d)
    clusters = []
    for items in groups.values():
        items.sort(key=lambda d: (d.created_at, d.id))
        run: list[Any] = []
        for d in items:
            if run and (d.created_at.date() - run[-1].created_at.date()).days > DUP_DAYS:
                if len(run) > 1:
                    clusters.append(run)
                run = []
            run.append(d)
        if len(run) > 1:
            clusters.append(run)
    clusters.sort(key=lambda c: c[0].created_at)
    place = _place(chosen)
    first_day = min((d.created_at.date() for d in docs), default=ctx.today)
    span_text = _span_text(start, end, first_day, ctx.today)
    _period_facts(ctx, result, start, end)
    f_days = ctx.facts.count(T("answer.label_dup_days"), DUP_DAYS, step=step, event=None, source="policy")
    f_n = ctx.facts.count(T("answer.label_dup_count"), len(clusters), step=step, event=ev, source="calc")
    result.fact_ids += [f_days.id, f_n.id]
    rule = T("answer.dup_rule", days=f_days.value)
    if not clusters:
        line = T("answer.dup_none", span=span_text, place=place)
        result.summary_lines, result.brief, result.keep_lines = [line, rule], line, 2
        return result
    lines = [T("answer.dup_head", span=span_text, place=place, count=f_n.value)]
    for c in clusters:
        rows = []
        for d in c:
            result.fact_ids.append(ctx.facts.text(T("label.document"), d.number, step=step, event=ev).id)
            result.fact_ids.append(ctx.facts.money(T("label.payment", number=d.number, date=format_date(d.created_at.date())), d.amount,
                                                   d.currency, step=step, event=ev).id)  # fmt: skip
            rows.append(T("answer.dup_row", number=d.number, date=format_date(d.created_at.date()), status=_status_word(d)))
        lines.append(T("answer.dup_item", counterparty=c[0].payee.name, amount=format_money(c[0].amount, c[0].currency), rows="; ".join(rows)))
        done = sum(d.status.value == "EXECUTED" for d in c)
        lines.append(T("answer.dup_twice") if done > 1 else T("answer.dup_once") if done == 1 else T("answer.dup_never"))
    lines.append(rule)
    del who
    result.summary_lines, result.brief, result.keep_lines = lines, lines[0], len(lines)
    return result


SPENDING = Operation(
    name=NAME,
    catalog_no=58,
    risk=RiskClass.READ,
    input_model=SpendingInput,
    handler=tz_spending,
    description_for_model=(
        "Сколько потрачено: по всем счетам или по названным, за период словами или датами, с разбивкой по счетам, получателям и "
        "назначению. Поступления (direction=in), кому ушло больше всего (mode=top), сравнение двух периодов (mode=compare), "
        "задвоенные платежи (mode=duplicates). Категорий у банка нет."
    ),
    section="accounts",
    example="Сколько я потратил с сентября?",
)

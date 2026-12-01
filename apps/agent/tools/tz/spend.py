"""Отчёт о тратах банка из ТЗ: по всем счетам (или по названному), за названный период, по получателям и назначению.

Категорий в данных банка нет — их помощник не выдумывает. Данные начинаются позже, чем спросили, — так и сказано.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import HISTORY_FROM, T, Z, all_payments, gap, purses, tail
from apps.common.agent_response import ResponseView
from apps.common.money import format_date, format_money, q
from apps.common.operations import RiskClass

MAX_PAYEES = 8
NAME = "tz_spending"


class SpendingInput(OpInput):
    period: str | None = Field(default=None, max_length=60, description="Период словами: «в ноябре». Не назван — вся история")
    date_from: date | None = Field(default=None, description="Начало периода, если названо датой")
    date_to: date | None = Field(default=None, description="Конец периода, если назван датой")
    account_id: str | None = Field(default=None, max_length=64, description="Один счёт, если человек его назвал; иначе все")
    by: Literal["account", "payee"] = Field(default="account", description="payee — подробно по получателям и назначению")


async def tz_spending(ctx: OpContext, args: SpendingInput) -> OpResult:
    step = ctx.step_id
    result = OpResult(summary_key="answer", keep_template=True)
    found = [p for p in await purses(ctx)]
    if not found:
        result.summary_lines = [T("money.no_accounts")]
        gap(result, "no_accounts")
        return result
    if args.date_from and args.date_to:
        start, end = args.date_from, args.date_to
    elif args.period:
        span = resolve_period(args.period, ctx.today)
        start, end = span.date_from, span.date_to
    else:
        start, end = HISTORY_FROM, ctx.today
    every = await all_payments(ctx, HISTORY_FROM, ctx.today)
    first = min((t.booked_at.date() for t, _, _ in every), default=None)
    rows = [r for r in every if start <= r[0].booked_at.date() <= end]
    one = next((p for p in found if p.acc.id == args.account_id), None)
    if args.account_id:
        rows = [r for r in rows if r[1].id == args.account_id]
    shown_from = format_date(start if start != HISTORY_FROM else (first or ctx.today))
    place = T("spend.place_one", acc=one.name) if one is not None else T("spend.place_all")
    span_text = T("spend.span", date_from=shown_from, date_to=format_date(end))
    lines: list[str] = []
    late = first is not None and start != HISTORY_FROM and start < first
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
    if one is None and args.by != "payee":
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


SPENDING = Operation(
    name=NAME,
    catalog_no=58,
    risk=RiskClass.READ,
    input_model=SpendingInput,
    handler=tz_spending,
    description_for_model=(
        "Сколько потрачено: по всем счетам или по одному, за период словами или датами, с разбивкой по счетам, получателям и "
        "назначению. Категорий у банка нет."
    ),
    section="accounts",
    example="Сколько я потратил с сентября?",
)

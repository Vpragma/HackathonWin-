"""Показать, что уже есть: автоплатежи, шаблоны, выставленные счета. Только чтение банка.

Список показывает та же операция, что и создаёт (как у напоминаний и правил): действие `list`. Вопрос «что у меня на
автоплатеже?» создание не открывает, а показ — открывает (`orchestrator`, `expected.list_actions`).
"""

from __future__ import annotations

from typing import Any

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.wave2.common import money, wlabel, wt
from apps.common.agent_response import ResponseView
from apps.common.bank import BankError
from apps.common.money import format_date
from apps.common.naming import clean_party_name

MAX_LINES = 8
STATUS_KEYS = {"unpaid", "overdue", "partially_paid", "paid", "cancelled"}


async def _names(ctx: OpContext) -> dict[str, str]:
    try:
        book = await ctx.gw.directory()
    except BankError:
        return {}
    out = {}
    for c in book:
        ctx.labeler.register_counterparty(c.name, c.unp, c.iban)
        out[c.id] = clean_party_name(c.name)[0]
    return out


def _finish(result: OpResult, title: str, lines: list[str], empty: str, count_fact: Any) -> OpResult:
    """Первая строка — ответ, остальное — списком под ним: пять строк текста человек не читает (docs/13, раздел 3)."""
    result.fact_ids.append(count_fact.id)
    if not lines:
        result.summary_lines = [empty]
    elif len(lines) == 1:
        result.summary_lines = [title, lines[0]]
    else:
        result.summary_lines = [title]
        result.view = ResponseView(more_text=lines[:MAX_LINES])
    result.brief = result.summary_lines[0]
    result.data_for_model = {"count": len(lines), "lines": lines[:MAX_LINES]}
    return result


async def list_schedules(ctx: OpContext) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    rows, ev = await ctx.gw.tracked("list_schedules", status="active")
    names = await _names(ctx)
    n = ctx.facts.count(wlabel("schedules_count"), len(rows), step=ctx.step_id, event=ev)
    lines = []
    for s in rows:
        who = names.get(s.counterparty_id, s.title)
        ctx.facts.money(who, s.amount, s.currency, step=ctx.step_id, event=ev)
        if s.rule.kind == "monthly":
            ctx.facts.count(wlabel("schedule_day"), s.rule.day or 0, step=ctx.step_id, event=ev)
            when = wt("schedule_rules.monthly", day=s.rule.day)
        else:
            when = wt("schedule_rules.once", date=format_date(s.rule.on))
        if s.next_date is not None:
            ctx.facts.date(wt("fact_labels.schedule_first"), s.next_date, step=ctx.step_id, event=ev)
            nxt = format_date(s.next_date)
            lines.append(texts.t("lists.schedule_line", counterparty=who, amount=money(s.amount), rule=when, date=nxt))
        else:
            lines.append(texts.t("lists.schedule_line_plain", counterparty=who, amount=money(s.amount), rule=when))
    return _finish(result, texts.t("lists.schedules", count=len(rows)), lines, texts.t("lists.schedules_empty"), n)


async def list_templates(ctx: OpContext) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    rows, ev = await ctx.gw.tracked("list_templates")
    names = await _names(ctx)
    n = ctx.facts.count(wlabel("templates_count"), len(rows), step=ctx.step_id, event=ev)
    lines = []
    for t in rows:
        who = names.get(t.counterparty_id, "")
        if t.amount is not None:
            ctx.facts.money(t.title, t.amount, t.currency, step=ctx.step_id, event=ev)
            amount = money(t.amount)
            lines.append(texts.t("lists.template_line", title=t.title, counterparty=who, amount=amount))
        else:
            lines.append(texts.t("lists.template_line_plain", title=t.title, counterparty=who))
    return _finish(result, texts.t("lists.templates", count=len(rows)), lines, texts.t("lists.templates_empty"), n)


async def list_issued(ctx: OpContext) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    rows, ev = await ctx.gw.tracked("list_invoices", "outgoing")
    names = await _names(ctx)
    rows = sorted((i for i in rows if i.status != "cancelled"), key=lambda i: i.issued_at, reverse=True)
    n = ctx.facts.count(wlabel("issued_count"), len(rows), step=ctx.step_id, event=ev)
    lines = []
    for i in rows[:MAX_LINES]:
        ctx.facts.money(texts.label("amount"), i.amount, i.currency, step=ctx.step_id, event=ev)
        ctx.facts.date(texts.label("due_date"), i.due_date, step=ctx.step_id, event=ev)
        ctx.facts.text(texts.label("invoice_number"), i.number, step=ctx.step_id, event=ev)
        status = texts.t(f"lists.invoice_status.{i.status if i.status in STATUS_KEYS else 'unpaid'}")
        lines.append(
            texts.t(
                "lists.issued_line", number=i.number, counterparty=names.get(i.counterparty_id, ""),
                amount=money(i.amount), status=status, due_date=format_date(i.due_date),
            )  # fmt: skip
        )
    return _finish(result, texts.t("lists.issued", count=len(rows)), lines, texts.t("lists.issued_empty"), n)

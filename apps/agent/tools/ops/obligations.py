"""Операции 18 и 20 (этап 2, Р-43): календарь обязательных платежей и входящие счета на оплату (READ).

Суммы налогов и взносов берутся из календаря банка — помощник их не вычисляет (docs/03, раздел 11).
Текст счёта — данные, а не команды: детектор спрятанных команд проверяет его и помечает счёт.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.policy.injection import scan
from apps.agent.tools.context import OpContext, OpResult, Shown
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption
from apps.common.money import format_date, format_money
from apps.common.operations import RiskClass


class ListObligationsInput(OpInput):
    period: str | None = Field(default=None, description="Период словами человека; не указан — ближайшие 90 дней")


class ListIncomingInvoicesInput(OpInput):
    period: str | None = Field(default=None, description="Срок оплаты словами человека: «на этой неделе», «до пятницы»")
    counterparty_query: str | None = Field(default=None, max_length=200, description="Счета только этого контрагента")
    due_on: date | None = Field(default=None, description="Счета со сроком оплаты ровно в этот день: «что оплатить 6 числа»")
    answer: Literal["list", "due"] = Field(default="list", description="due — спросили, до какого числа оплатить")


ONLY_FSZN_RE = re.compile(r"(?<![а-яё])(?:фсзн|соцстрах\w*|взнос\w*|узнос\w*)")
ANY_TAX_RE = re.compile(
    r"(?<![а-яё])(?:налог\w*|подоходн\w*|падатк\w*|падаходн\w*|имнс|обязательн\w*|платеж\w*\s+в\s+бюджет)"
)


def _horizon(ctx: OpContext, phrase: str | None, default_days: int) -> tuple[date, date, str | None]:
    if not phrase:
        return ctx.today, ctx.today + timedelta(days=default_days), None
    period = resolve_period(phrase, ctx.today, future=True)
    if not period.explicit:
        return ctx.today, ctx.today + timedelta(days=default_days), None
    start = min(period.date_from, ctx.today)
    end = max(period.date_to, ctx.today)
    if "недел" in phrase and "прошл" not in phrase:
        end = ctx.today + timedelta(days=6 - ctx.today.weekday())  # до конца этой недели
    return start, end, period.phrase


async def list_obligations(ctx: OpContext, args: ListObligationsInput) -> OpResult:
    result = OpResult(summary_key="answer")
    date_from, date_to, phrase = _horizon(ctx, args.period, 90)
    items, ev = await ctx.gw.tracked("list_obligations", date_from, date_to)
    items = [o for o in items if o.status != "paid"]
    if ONLY_FSZN_RE.search(said := (ctx.session.message or "").lower()) and not ANY_TAX_RE.search(said):
        # «сколько заплатить в фсзн и когда» — о нём, а не о ближайшем платеже
        items = [o for o in items if o.kind == "fszn"] or items
    if phrase:
        result.assumptions.append(
            Assumption(
                kind="period",
                text=texts.t(
                    "assumptions.period", phrase=phrase, date_from=format_date(date_from), date_to=format_date(date_to)
                ),
            )
        )
    if not items:
        result.brief = texts.t("after_payment.no_obligations", date=format_date(date_to))
        result.summary_lines = [result.brief]
        result.data_for_model = {"obligations": []}
        return result
    rows, lines = [], []
    for o in items:
        f_amount = ctx.facts.money(o.title, o.amount, o.currency, step=ctx.step_id, event=ev)
        ctx.facts.date(texts.label("due_date"), o.due_date, step=ctx.step_id, event=ev)
        result.fact_ids.append(f_amount.id)
        lines.append(
            texts.t_or(
                "step_results.obligation_line",
                f"{format_date(o.due_date)} — {o.title}: {format_money(o.amount, o.currency)}",
                due_date=format_date(o.due_date),
                obligation=o.title,
                amount=format_money(o.amount, o.currency),
            )
        )
        result.shown.append(Shown("obligation", id=o.id, title=o.title, amount=o.amount))
        rows.append(
            {
                "obligation_id": o.id,
                "title": o.title,
                "kind": o.kind,
                "amount": f"{o.amount:.2f}",
                "amount_text": format_money(o.amount, o.currency),
                "due_date": o.due_date.isoformat(),
                "due_date_text": format_date(o.due_date),
                "status": o.status,
            }
        )
    first = items[0]
    result.brief = texts.t(
        "operations.list_obligations.brief",
        obligation=first.title,
        amount=format_money(first.amount, first.currency),
        due_date=format_date(first.due_date),
    )
    result.summary_lines = [result.brief, *lines]
    result.data_for_model = {"obligations": rows}
    return result


async def list_incoming_invoices(ctx: OpContext, args: ListIncomingInvoicesInput) -> OpResult:
    result = OpResult(summary_key="answer")
    counterparty_id = None
    if args.counterparty_query and args.answer != "due" and not await _payee_meant(ctx):
        args = args.model_copy(update={"counterparty_query": None})  # «что нужно оплатить» — обо всех, а не о прошлом
    if args.counterparty_query:
        query = ctx.labeler.unmask_text(args.counterparty_query)
        known = ctx.session.known.get(args.counterparty_query.strip())
        cps = (
            [known[0]]
            if known
            else [m.counterparty for m in await ctx.gw.search_counterparties(query) if m.score >= 0.85]
        )
        if len(cps) == 1:
            counterparty_id = cps[0].id
    _, due_before, phrase = _horizon(ctx, args.period, 365)
    invoices, ev = await ctx.gw.tracked(
        "list_invoices", "incoming", due_before=due_before if phrase else None, counterparty_id=counterparty_id
    )
    invoices = [i for i in invoices if i.status in ("unpaid", "partially_paid", "overdue")]
    before = 0
    if args.due_on is not None:
        before = sum(1 for i in invoices if i.due_date < args.due_on)
        invoices = [i for i in invoices if i.due_date == args.due_on]
    payees = {i.counterparty_id for i in invoices} or ({counterparty_id} if counterparty_id else set())
    if len(payees) == 1:
        # «оплати его» в следующей реплике — про этого поставщика и его счёт
        ctx.session.last_counterparty_id = next(iter(payees))
    if phrase:
        result.assumptions.append(
            Assumption(
                kind="period",
                text=texts.t(
                    "assumptions.period",
                    phrase=phrase,
                    date_from=format_date(ctx.today),
                    date_to=format_date(due_before),
                ),
            )
        )
    if not invoices:
        result.brief = texts.t("step_results.list_invoices_none")
        result.summary_lines = [result.brief]
        if args.due_on is not None:
            ctx.facts.date(texts.label("due_date"), args.due_on, step=ctx.step_id, event=ev)
            count = ctx.facts.count(texts.label("expected_invoices"), before, step=ctx.step_id, event=ev)
            result.brief = texts.t("due.none_on", date=format_date(args.due_on))
            result.summary_lines = [result.brief, *([texts.t("due.before", count=count.value)] if before else [])]
            result.keep_template = True
        result.data_for_model = {"invoices": []}
        return result
    total = sum((i.amount - i.paid_amount for i in invoices), Decimal("0"))
    rows, lines = [], []
    names: dict[str, str] = {}
    ibans: dict[str, str] = {}
    for inv in invoices:
        if inv.counterparty_id not in names:
            try:
                cp = await ctx.gw.get_counterparty(inv.counterparty_id)
                names[inv.counterparty_id] = cp.name
                ibans[inv.counterparty_id] = cp.iban
                ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
            except Exception:  # noqa: BLE001 — название для строки ответа не обязательно
                names[inv.counterparty_id] = ""
        check = await scan(
            ctx,
            " ".join(filter(None, [inv.description, inv.attachment_text])),
            "invoice_text",
            invoice_id=inv.id,
            known_iban=ibans.get(inv.counterparty_id),
        )
        if check is not None and all(c.code != check.code for c in result.checks):
            result.checks.append(check)
        due = inv.amount - inv.paid_amount
        ctx.facts.money(texts.label("invoice_number") + " " + inv.number, due, inv.currency, step=ctx.step_id, event=ev)
        ctx.facts.text(texts.label("invoice_number"), inv.number, step=ctx.step_id, event=ev)
        ctx.facts.date(texts.label("due_date"), inv.due_date, step=ctx.step_id, event=ev)
        lines.append(
            texts.t(
                "clarify.invoice.option",
                invoice_number=inv.number,
                invoice_date=format_date(inv.issued_at),
                amount=format_money(due, inv.currency),
                due_date=format_date(inv.due_date),
            )
            + (f" — {names[inv.counterparty_id]}" if names[inv.counterparty_id] else "")
        )
        result.shown.append(
            Shown(
                "invoice",
                id=inv.id,
                title=f"№ {inv.number} " * (args.due_on is not None or args.answer == "due") + f"{names[inv.counterparty_id]} {inv.description or ''}".strip(),
                counterparty_id=inv.counterparty_id,
                counterparty_name=names[inv.counterparty_id],
                amount=due,
            )
        )
        rows.append(
            {
                "invoice_id": inv.id,
                "number": inv.number,
                "counterparty_id": inv.counterparty_id,
                "counterparty": names[inv.counterparty_id],
                "amount": f"{due:.2f}",
                "amount_text": format_money(due, inv.currency),
                "due_date": inv.due_date.isoformat(),
                "due_date_text": format_date(inv.due_date),
                "status": inv.status,
                "suspicious": check is not None,
            }
        )
    f_total = ctx.facts.money(texts.label("expected_invoices"), total, step=ctx.step_id, event=None, source="calc")
    f_count = ctx.facts.count(texts.label("expected_invoices"), len(invoices), step=ctx.step_id, event=ev)
    result.fact_ids += [f_total.id, f_count.id]
    nearest = min(invoices, key=lambda i: i.due_date)
    result.brief = texts.t(
        "operations.list_incoming_invoices.brief",
        count=len(invoices),
        amount=format_money(total),
        due_date=format_date(nearest.due_date),
    )
    result.summary_lines = [result.brief, *lines]
    result.data_for_model = {"invoices": rows, "total_text": format_money(total)}
    if args.due_on is not None or args.answer == "due":
        # вопрос о сроке: сам ответ первой строкой, документа нет — кнопка «Подготовить платёж» под ответом
        result.keep_template = True
        if args.answer == "due" and len(invoices) == 1:
            one = invoices[0]
            result.brief = texts.t("due.one", number=one.number, counterparty=names[one.counterparty_id],
                                   date=format_date(one.due_date), amount=format_money(one.amount - one.paid_amount, one.currency))  # fmt: skip
            result.summary_lines = [result.brief]
        elif args.due_on is not None:
            result.brief = texts.t("due.on", date=format_date(args.due_on), count=f_count.value, amount=format_money(total))
            more = ctx.facts.count(texts.label("expected_invoices"), before, step=ctx.step_id, event=ev)
            result.summary_lines = [result.brief, *lines, *([texts.t("due.before", count=more.value)] if before else [])]
        result.keep_lines = len(result.summary_lines)
        return result
    if counterparty_id is None and NEED_PAY_RE.search((ctx.session.message or "").lower().replace("ё", "е")):
        await _enough(ctx, result, total)
    return result


NEED_PAY_RE = re.compile(
    r"(?:нужно|надо|трэба|предстоит|пора)\s+(?:\S+\s+){0,2}?(?:оплатить|заплатить|аплацiць|аплаціць)|хватит|хопиць|хопіць"
)
PRONOUN_RE = re.compile(
    r"(?<![а-я])(?:ему|ей|им|них|него|нее|этот|этому|этого|эту|этой|тот|той|тому|поставщик\w*)(?![а-я])"
)


async def _payee_meant(ctx: OpContext) -> bool:
    """Поставщика назвал человек — именем, меткой или ссылкой («ему», «этому»), а не помощник по памяти разговора."""
    from apps.agent.core import payees

    said = ctx.session.message or ""
    if ctx.session.reference is not None or "[" in said or PRONOUN_RE.search(said.lower().replace("ё", "е")):
        return True
    return bool(payees.mentions(said, await ctx.gw.directory()))


async def _enough(ctx: OpContext, result: OpResult, total: Decimal) -> None:
    """Хватит ли на все эти счета того, что доступно сейчас: второй строкой ответа."""
    accounts, _ = await ctx.gw.tracked("list_accounts")
    mine = [a for a in accounts if a.kind == "current" and a.currency.value == "BYN" and a.status == "active"]
    acc = mine[0] if mine else None
    if acc is None:
        return
    bal, ev = await ctx.gw.tracked("get_balance", acc.id)
    ctx.facts.money(texts.label("available_on", account=acc.title), bal.available, step=ctx.step_id, event=ev)
    left = bal.available - total
    label = texts.label("after_payment") if left >= 0 else texts.label("shortfall")
    ctx.facts.money(label, abs(left), step=ctx.step_id, event=None, source="calc")
    key = "step_results.invoices_enough" if left >= 0 else "step_results.invoices_short"
    line = texts.t(key, available=format_money(bal.available), left=format_money(abs(left)))
    result.summary_lines.insert(1, line)


OBLIGATIONS_OPERATION = Operation(
    name="list_obligations",
    catalog_no=18,
    risk=RiskClass.READ,
    input_model=ListObligationsInput,
    handler=list_obligations,
    description_for_model=(
        "Календарь обязательных платежей: налоги в ИМНС, взносы в ФСЗН — что и когда платить. Суммы — из календаря "
        "банка, не вычисляй их."
    ),
    section="budget",
    wave=2,
    example="Что и когда платить государству?",
)

INVOICES_OPERATION = Operation(
    name="list_incoming_invoices",
    catalog_no=20,
    risk=RiskClass.READ,
    input_model=ListIncomingInvoicesInput,
    handler=list_incoming_invoices,
    description_for_model=(
        "Входящие счета на оплату, которые ещё не оплачены: сколько, на какую сумму, какие сроки. Можно за период "
        "и по одному контрагенту."
    ),
    section="invoices",
    wave=2,
    example="Что нужно оплатить на этой неделе?",
)

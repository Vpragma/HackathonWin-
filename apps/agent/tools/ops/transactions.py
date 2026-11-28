"""Операция 2: выписка и поиск операций (READ). Период считает код и называет точные даты."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.policy.injection import scan
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption
from apps.common.money import format_date, format_money, parse_amount
from apps.common.operations import RiskClass

MAX_LINES = 10


class SearchTransactionsInput(OpInput):
    period: str | None = Field(
        default=None, description="Период словами человека: «вчера», «в прошлом месяце», «за ноябрь»"
    )
    date_from: date | None = Field(default=None, description="Начало периода, если даты названы точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    account_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Счёт acc_…; не указан — все счета"
    )
    query: str | None = Field(default=None, description="Контрагент (метка или название) или слова из назначения")
    direction: Literal["debit", "credit"] | None = Field(
        default=None, description="debit — списания, credit — поступления"
    )
    amount: str | None = Field(default=None, description="Точная сумма операции, например «45»")


async def search_transactions(ctx: OpContext, args: SearchTransactionsInput) -> OpResult:
    result = OpResult(summary_key="answer")
    if args.date_from or args.date_to:
        date_from = args.date_from or args.date_to
        date_to = args.date_to or args.date_from
        assert date_from is not None and date_to is not None
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        phrase, explicit = args.period or f"{format_date(date_from)}–{format_date(date_to)}", True
    else:
        period = resolve_period(args.period, ctx.today)
        date_from, date_to, phrase, explicit = period.date_from, period.date_to, period.phrase, period.explicit
    result.assumptions.append(
        Assumption(
            kind="period",
            text=texts.t(
                "assumptions.period", phrase=phrase, date_from=format_date(date_from), date_to=format_date(date_to)
            ),
        )
    )
    if not explicit:
        result.assumptions.append(
            Assumption(kind="period", text=texts.t("assumptions.today", date=format_date(ctx.today)))
        )

    counterparty_id = None
    text_query = None
    if args.query:
        query = ctx.labeler.unmask_text(args.query).strip()
        matches = await ctx.gw.search_counterparties(query)
        good = [m for m in matches if m.score >= 0.85]
        if len(good) == 1:
            counterparty_id = good[0].counterparty.id
            ctx.labeler.register_counterparty(
                good[0].counterparty.name, good[0].counterparty.unp, good[0].counterparty.iban
            )
        else:
            text_query = query

    amount: Decimal | None = parse_amount(args.amount) if args.amount else None
    accounts, _ = await ctx.gw.tracked("list_accounts")
    if args.account_id:
        accounts = [a for a in accounts if a.id == args.account_id]

    async def fetch(acc):
        return await ctx.gw.tracked(
            "list_transactions",
            acc.id,
            date_from,
            date_to,
            query=text_query,
            direction=args.direction,
            counterparty_id=counterparty_id,
            amount_min=amount,
            amount_max=amount,
        )

    found = await asyncio.gather(*(fetch(a) for a in accounts))
    # итоги за период — ответ на «сколько потратил / сколько пришло» одним числом; считает код в Decimal
    totals: dict[tuple[str, str], Decimal] = {}
    for txs, _ in found:
        for tx in txs:
            key = (tx.direction, tx.currency.value)
            totals[key] = totals.get(key, Decimal("0")) + tx.amount
    rows = []
    lines = []
    total = 0
    first_event = None
    for txs, ev in found:
        first_event = first_event or ev
        for tx in txs:
            total += 1
            if tx.counterparty_name:
                ctx.labeler.label("counterparty", tx.counterparty_name)
            flagged = await scan(ctx, tx.purpose, "purpose")
            if flagged is not None:
                if all(c.code != flagged.code for c in result.checks):
                    result.checks.append(flagged)
                # текст назначения с командой не цитируем человеку: это данные, а не сообщение ему
                tx = tx.model_copy(update={"purpose": texts.t_or("checks.suspicious_content.title", "")})
            if len(rows) >= MAX_LINES:
                continue
            direction_word = texts.t_or(f"directions.{tx.direction}", tx.direction)
            ctx.facts.money(
                texts.label(
                    "transaction_amount",
                    direction=direction_word[:1].upper() + direction_word[1:],
                    date=format_date(tx.booked_at.date()),
                ),
                tx.amount,
                tx.currency,
                step=ctx.step_id,
                event=ev,
            )
            ctx.facts.date(texts.label("transaction_date"), tx.booked_at.date(), step=ctx.step_id, event=ev)
            rows.append(
                {
                    "transaction_id": tx.id,
                    "date": tx.booked_at.date().isoformat(),
                    "direction": tx.direction,
                    "amount": f"{tx.amount:.2f}",
                    "amount_text": format_money(tx.amount, tx.currency),
                    "date_text": format_date(tx.booked_at.date()),
                    "currency": tx.currency.value,
                    "counterparty": tx.counterparty_name,
                    "purpose": tx.purpose,
                    "category": tx.category,
                }
            )
            lines.append(
                texts.t_or(
                    "step_results.transaction_line" if tx.purpose else "step_results.transaction_line_no_purpose",
                    f"{format_date(tx.booked_at.date())} — {format_money(tx.amount, tx.currency)}",
                    date=format_date(tx.booked_at.date()),
                    direction=texts.t_or(
                        f"directions.{tx.direction}", "списание" if tx.direction == "debit" else "поступление"
                    ),
                    amount=format_money(tx.amount, tx.currency),
                    counterparty=tx.counterparty_name or "—",
                    purpose=tx.purpose,
                )
            )
    count_fact = (
        ctx.facts.count(texts.label("transactions_found"), total, step=ctx.step_id, event=first_event)
        if len(found) == 1
        else ctx.facts.count(texts.label("transactions_found"), total, step=ctx.step_id, event=None, source="calc")
    )
    ctx.facts.date(texts.label("period_from"), date_from, step=ctx.step_id, event=None, source="calc")
    ctx.facts.date(texts.label("period_to"), date_to, step=ctx.step_id, event=None, source="calc")
    result.fact_ids.append(count_fact.id)
    key = "operations.search_transactions.brief" if total else "operations.search_transactions.brief_none"
    result.brief = texts.t(key, date_from=format_date(date_from), date_to=format_date(date_to), count=total)
    head: list[str] = []
    totals_for_model: dict[str, str] = {}
    for direction in ("debit", "credit"):
        if args.direction and args.direction != direction:
            continue
        for (d, currency), value in sorted(totals.items()):
            if d != direction or value == 0:
                continue
            label = texts.label("spent_total" if direction == "debit" else "received_total")
            fact = ctx.facts.money(label, value, currency, step=ctx.step_id, event=None, source="calc")
            result.fact_ids.append(fact.id)
            key = "step_results.spent_total" if direction == "debit" else "step_results.received_total"
            head.append(
                texts.t(
                    key,
                    date_from=format_date(date_from),
                    date_to=format_date(date_to),
                    amount=format_money(value, currency),
                )
            )
            totals_for_model[f"{direction}_{currency}_text"] = format_money(value, currency)
    result.summary_lines = [*head, result.brief, *lines] if head else [result.brief, *lines]
    result.data_for_model = {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "count": total,
        "totals": totals_for_model,
        "transactions": rows,
        "shown": len(rows),
    }
    return result


OPERATION = Operation(
    name="search_transactions",
    catalog_no=2,
    risk=RiskClass.READ,
    input_model=SearchTransactionsInput,
    handler=search_transactions,
    description_for_model=(
        "Поиск операций в выписке: списания и поступления за период, по контрагенту, по сумме. Период передавай "
        "словами человека в period («вчера», «в прошлом месяце») — даты посчитает код."
    ),
    section="accounts",
    example="Что за списание 45 рублей вчера?",
)

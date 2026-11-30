"""Операция 34: сводка дня (READ). Только факты из банка, без советов: что пришло и ушло сегодня, сколько
доступно, что ждёт подписи, какой обязательный платёж ближайший и сколько просрочено у покупателей.

Все числа — из ответов банка или посчитаны кодом в Decimal; каждая строка итога собрана кодом (`keep_template`),
модель её не пересказывает.
"""

from __future__ import annotations

from datetime import date, timedelta

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import Z, money, set_view, sum_money, wlabel
from apps.agent.tools.wave2.reminder import active_reminders
from apps.common.bank import DocStatus
from apps.common.money import format_date
from apps.common.operations import RiskClass

OBLIGATION_HORIZON_DAYS = 45


class DailyDigestInput(OpInput):
    """Аргументов нет: сводка всегда за сегодня и по основному счёту."""


async def daily_digest(ctx: OpContext, args: DailyDigestInput) -> OpResult:  # noqa: ARG001
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    today = ctx.today
    accounts, ev_acc = await ctx.gw.tracked("list_accounts")
    acc = next((a for a in accounts if a.is_default), accounts[0] if accounts else None)
    f_date = ctx.facts.date(wlabel("digest_date"), today, step=step, event=ev_acc, source="calc")
    result.fact_ids.append(f_date.id)
    lines = [texts.t("digest.title", date=format_date(today))]
    table: list[str] = []
    income = expense = Z
    f_bal = None
    if acc is not None:
        ctx.labeler.label("iban", acc.iban)
        rows, ev_tx = await ctx.gw.tracked("list_transactions", acc.id, today, today)
        income = sum_money(t.amount for t in rows if t.direction == "credit")
        expense = sum_money(t.amount for t in rows if t.direction == "debit")
        f_in = ctx.facts.money(wlabel("digest_income"), income, acc.currency, step=step, event=ev_tx, source="calc")
        f_out = ctx.facts.money(wlabel("digest_expense"), expense, acc.currency, step=step, event=ev_tx, source="calc")
        balance, ev_bal = await ctx.gw.tracked("get_balance", acc.id)
        f_bal = ctx.facts.money(
            wlabel("digest_available"), balance.available, balance.currency, step=step, event=ev_bal
        )
        result.fact_ids += [f_in.id, f_out.id, f_bal.id]
        if rows:
            table += [f_in.id, f_out.id]  # движений нет — таблицы из нулей тоже нет
            lines.append(texts.t("digest.income", amount=money(income, acc.currency)))
            lines.append(texts.t("digest.expense", amount=money(expense, acc.currency)))
        lines.append(texts.t("digest.balance", amount=money(balance.available, balance.currency)))

    docs, ev_docs = await ctx.gw.tracked("list_documents", limit=100)
    waiting = [d for d in docs if d.status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE)]
    f_wait = ctx.facts.count(wlabel("digest_awaiting"), len(waiting), step=step, event=ev_docs)
    result.fact_ids.append(f_wait.id)
    if waiting:
        table.append(f_wait.id)
        lines.append(texts.t("digest.awaiting_signature", count=len(waiting)))

    horizon = today + timedelta(days=OBLIGATION_HORIZON_DAYS)
    obligations, ev_obl = await ctx.gw.tracked("list_obligations", today, horizon)
    upcoming = sorted((o for o in obligations if o.status != "paid"), key=lambda o: (o.due_date, o.id))
    if upcoming:
        nearest = upcoming[0]
        f_obl = ctx.facts.money(wlabel("digest_obligation", obligation=nearest.title), nearest.amount, nearest.currency,
                                step=step, event=ev_obl)  # fmt: skip
        f_due = ctx.facts.date(wlabel("digest_obligation_due"), nearest.due_date, step=step, event=ev_obl)
        result.fact_ids += [f_obl.id, f_due.id]
        table.append(f_obl.id)
        lines.append(
            texts.t(
                "digest.next_obligation",
                obligation=nearest.title,
                amount=money(nearest.amount, nearest.currency),
                due_date=format_date(nearest.due_date),
            )
        )

    invoices, ev_inv = await ctx.gw.tracked("list_invoices", "outgoing", status="overdue")
    overdue = [i for i in invoices if i.amount > i.paid_amount]
    if overdue:
        debt = sum_money(i.amount - i.paid_amount for i in overdue)
        f_cnt = ctx.facts.count(wlabel("digest_overdue_count"), len(overdue), step=step, event=ev_inv)
        f_debt = ctx.facts.money(wlabel("digest_overdue_total"), debt, step=step, event=ev_inv, source="calc")
        result.fact_ids += [f_cnt.id, f_debt.id]
        table.append(f_debt.id)
        lines.append(texts.t("digest.overdue_debtors", count=len(overdue), amount=money(debt)))

    reminders, _ = await active_reminders(ctx)
    for doc in reminders[:5]:
        d = doc.details
        try:
            when = date.fromisoformat(str(d.get("remind_on"))) if d.get("remind_on") else None
        except ValueError:
            when = None
        if when is not None and when <= today and d.get("text"):
            # напоминание человека на сегодня — главное в сводке: сразу под заголовком, а не в конце списка
            lines.insert(1, texts.t("reminders.due", text=d["text"]))

    if len(lines) <= 2 and not waiting:  # ни движений, ни документов, ни сроков — так и говорим
        lines.append(texts.t("digest.nothing"))
    result.summary_lines = lines
    set_view(ctx, result, f_bal.id if f_bal is not None else f_wait.id, table)
    currency = acc.currency if acc is not None else "BYN"
    result.brief = texts.t("operations.daily_digest.brief", date=format_date(today), income=money(income, currency),
                           expense=money(expense, currency), count=len(waiting))  # fmt: skip
    result.data_for_model = {
        "date": today.isoformat(),
        "income": f"{income:.2f}",
        "expense": f"{expense:.2f}",
        "awaiting_signature": len(waiting),
        "next_obligation_id": upcoming[0].id if upcoming else None,
        "overdue_invoices": len(overdue),
    }
    return result


OPERATION = Operation(
    name="daily_digest",
    catalog_no=34,
    risk=RiskClass.READ,
    input_model=DailyDigestInput,
    handler=daily_digest,
    description_for_model=(
        "Сводка дня одним ответом: поступления и списания за сегодня, доступный остаток, сколько документов ждёт "
        "подписи, ближайший обязательный платёж, просроченные счета покупателей. Вызывай на «что нового за день», "
        "«есть что важное на сегодня», «сводка дня». Аргументов нет. Узкий вопрос — не сводка: «были сегодня "
        "поступления?» — операции за день (search_transactions), «что с моими платежами» — статусы документов "
        "(get_document_status)."
    ),
    section="service",
    wave=3,
    example="Что нового за день?",
)

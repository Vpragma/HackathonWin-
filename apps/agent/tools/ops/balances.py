"""Операция 1: остатки по счетам (READ), сейчас или на дату.

Ответ — коротко (docs/13, раздел 3): первой строкой главный счёт, второй — остальные одной строкой; все счета
таблицей под ответом. Остаток на дату («сколько было на 1 ноября», «на конец октября») — остаток на конец дня
из выписки банка: его считает банк, а не помощник.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import day_from_words
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, ResponseView
from apps.common.bank import Balance, BankError
from apps.common.money import format_date, format_money
from apps.common.operations import RiskClass

PAST_RE = re.compile(r"(?<![а-яё])(был[оа]?|на\s+(конец|начало|\d)|вчера|позавчера)(?![а-яё])", re.IGNORECASE)


class GetBalancesInput(OpInput):
    account_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Один счёт acc_…; не указан — все счета"
    )
    as_of: date | None = Field(default=None, description="Остаток на эту дату (на конец дня), если спросили о прошлом")
    when: str | None = Field(
        default=None, max_length=60, description="Дата словами человека: «на 1 ноября», «на конец октября», «вчера»"
    )


def _as_of(ctx: OpContext, args: GetBalancesInput) -> date | None:
    """На какую дату остаток: названа точно, словами в аргументе или в реплике человека — «на 1 ноября»,
    «на конец октября», «было вчера». Код понимает дату сам, даже если модель её не передала."""
    from apps.agent.core.references import asked_part

    message = ctx.session.message or ""
    said = asked_part(message)
    if said != message and not PAST_RE.search(said) and day_from_words(said, ctx.today) is None:
        return None  # «…вчера звонил бухгалтер… скажи просто, сколько у меня денег»: день из рассказа — не о нём вопрос
    if args.as_of:
        return min(args.as_of, ctx.today)
    for phrase in (args.when, said if PAST_RE.search(said) else None):
        day = day_from_words(phrase, ctx.today)
        if day is not None:
            return day
    return None


async def get_balances(ctx: OpContext, args: GetBalancesInput) -> OpResult:
    accounts, accounts_ev = await ctx.gw.tracked("list_accounts")
    if args.account_id:
        accounts = [a for a in accounts if a.id == args.account_id]
    accounts = [a for a in accounts if a.status != "closed"]
    for acc in accounts:
        ctx.labeler.label("iban", acc.iban)
    day = _as_of(ctx, args)
    if day is not None and day < ctx.today:
        return await _balances_on(ctx, accounts, day)

    async def balance_of(acc) -> tuple[Balance, str | None]:
        if acc.balance is not None:
            return acc.balance, accounts_ev
        return await ctx.gw.tracked("get_balance", acc.id)

    balances = await asyncio.gather(*(balance_of(a) for a in accounts))
    result = OpResult()
    count = ctx.facts.count(texts.label("accounts_count"), len(accounts), step=ctx.step_id, event=accounts_ev)
    result.fact_ids.append(count.id)
    rows = []
    table: list[str] = []
    lines: list[str] = []
    own_line = held_line = ""
    ctx.session.funds = set()  # чем банк объяснил разницу между остатком и доступным: об этом ответ и говорит
    for acc, (bal, ev) in zip(accounts, balances, strict=True):
        fact = ctx.facts.money(
            texts.label("available_on", account=acc.title), bal.available, bal.currency, step=ctx.step_id, event=ev
        )
        result.fact_ids.append(fact.id)
        table.append(fact.id)
        if bal.balance != bal.available:
            f2 = ctx.facts.money(
                texts.label("balance_on", account=acc.title), bal.balance, bal.currency, step=ctx.step_id, event=ev
            )
            result.fact_ids.append(f2.id)
        lines.append(
            texts.t("step_results.get_balance", account=acc.title, available=format_money(bal.available, bal.currency))
        )
        if bal.overdraft is not None and acc.is_default:
            # в «доступно» уже есть овердрафт: сколько здесь своих денег, человек должен видеть сразу
            ctx.facts.money(texts.label("overdraft_limit"), bal.overdraft, bal.currency, step=ctx.step_id, event=ev)
            own_line = texts.t(
                "step_results.balance_overdraft",
                own=format_money(bal.balance, bal.currency),
                overdraft=format_money(bal.overdraft, bal.currency),
            )
        reserved, overdraft = bal.blocked > 0, bal.overdraft is not None and bal.overdraft > 0
        ctx.session.funds |= {k for k, on in (("held", reserved), ("overdraft", overdraft)) if on}
        money = {
            "balance": format_money(bal.balance, bal.currency),
            "reserved": format_money(bal.blocked, bal.currency),
            "overdraft": format_money(bal.overdraft, bal.currency) if bal.overdraft is not None else "",
        }
        if reserved:
            ctx.facts.money(texts.label("reserved_on", account=acc.title), bal.blocked, bal.currency, step=ctx.step_id,
                            event=ev)  # fmt: skip
        if acc.is_default and reserved:
            held_line = texts.t("step_results.balance_reserved" + ("_own" if overdraft else ""), **money)
        elif acc.is_default and not overdraft and bal.balance != bal.available:
            held_line = texts.t("step_results.balance_only", **money)  # банк причины не назвал — и мы не называем
        why = [k for k, on in (("overdraft", overdraft), ("reserved", reserved)) if on] or ["unknown"]
        note = " ".join(texts.t(f"balance_why.{k}", **money) for k in why) if bal.balance != bal.available else ""
        rows.append(
            {
                **({"difference": note} if note else {}),
                "account_id": acc.id,
                "title": acc.title,
                "kind": acc.kind,
                "currency": bal.currency.value,
                "available": f"{bal.available:.2f}",
                "available_text": format_money(bal.available, bal.currency),
                "balance": f"{bal.balance:.2f}",
                "status": acc.status,
            }
        )
    # Коротко: главный счёт первой строкой, остальные — одной строкой «Ещё: …» (таблица всех счетов — ниже)
    if len(lines) > 1:
        others = [
            texts.t(
                "step_results.balance_more_item", account=acc.title, available=format_money(bal.available, bal.currency)
            )
            for acc, (bal, _) in list(zip(accounts, balances, strict=True))[1:]
        ]
        result.summary_lines = [lines[0], texts.t("step_results.balance_more", items="; ".join(others))]
        result.view = ResponseView(table_fact_ids=table)
    else:
        result.summary_lines = lines
    if why_line := " ".join(line for line in (own_line, held_line) if line):
        result.summary_lines.insert(1, why_line)
    result.brief = texts.t("operations.get_balances.brief", count=len(accounts))
    result.data_for_model = {"accounts": rows}
    result.summary_key = "answer"
    return result


async def _balances_on(ctx: OpContext, accounts: list, day: date) -> OpResult:
    """Остаток на конец дня `day` по выписке банка: банк отдаёт остаток на конец периода по всему счёту."""
    result = OpResult(summary_key="answer", keep_template=True)
    table: list[str] = []
    lines: list[str] = []
    items: list[str] = []
    rows = []
    for acc in accounts:
        try:
            st, ev = await ctx.gw.tracked("get_statement_report", acc.id, day, day)
        except BankError:
            continue
        fact = ctx.facts.money(
            texts.label("balance_on_date", account=acc.title, date=format_date(day)),
            st.closing_balance,
            acc.currency,
            step=ctx.step_id,
            event=ev,
        )
        result.fact_ids.append(fact.id)
        table.append(fact.id)
        lines.append(
            texts.t(
                "step_results.balance_on_date",
                account=acc.title,
                date=format_date(day),
                balance=format_money(st.closing_balance, acc.currency),
            )
        )
        items.append(
            texts.t(
                "step_results.balance_more_item",
                account=acc.title,
                available=format_money(st.closing_balance, acc.currency),
            )
        )
        rows.append(
            {"account_id": acc.id, "title": acc.title, "date": day.isoformat(), "balance": f"{st.closing_balance:.2f}"}
        )
    ctx.facts.date(texts.label("balance_date"), day, step=ctx.step_id, event=None, source="calc")
    result.assumptions.append(
        Assumption(kind="period", text=texts.t("assumptions.balance_on_date", date=format_date(day)))
    )
    if not lines:
        result.summary_lines = [texts.t("step_results.balance_on_date_none", date=format_date(day))]
    elif len(lines) > 1:
        result.summary_lines = [lines[0], texts.t("step_results.balance_more", items="; ".join(items[1:]))]
        result.view = ResponseView(table_fact_ids=table)
    else:
        result.summary_lines = lines
    result.brief = texts.t("operations.get_balances.brief_on_date", date=format_date(day))
    result.data_for_model = {"as_of": day.isoformat(), "accounts": rows}
    return result


OPERATION = Operation(
    name="get_balances",
    catalog_no=1,
    risk=RiskClass.READ,
    input_model=GetBalancesInput,
    handler=get_balances,
    description_for_model=(
        "Остатки и доступные суммы по счетам клиента — сейчас или на дату в прошлом (as_of или when словами: "
        "«на 1 ноября», «на конец октября»). Вызывай, когда спрашивают, сколько денег, хватит ли, какой остаток, "
        "в том числе в валюте: «а долларов сколько?», «сколько евро». Без аргументов — все счета сейчас."
    ),
    section="accounts",
    example="Сколько у меня денег?",
)

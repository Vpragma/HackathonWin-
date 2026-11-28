"""Операция 1: остатки по счетам (READ)."""

from __future__ import annotations

import asyncio

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.common.bank import Balance
from apps.common.money import format_money
from apps.common.operations import RiskClass


class GetBalancesInput(OpInput):
    account_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Один счёт acc_…; не указан — все счета"
    )


async def get_balances(ctx: OpContext, args: GetBalancesInput) -> OpResult:
    accounts, accounts_ev = await ctx.gw.tracked("list_accounts")
    if args.account_id:
        accounts = [a for a in accounts if a.id == args.account_id]
    accounts = [a for a in accounts if a.status != "closed"]
    for acc in accounts:
        ctx.labeler.label("iban", acc.iban)

    async def balance_of(acc) -> tuple[Balance, str | None]:
        if acc.balance is not None:
            return acc.balance, accounts_ev
        return await ctx.gw.tracked("get_balance", acc.id)

    balances = await asyncio.gather(*(balance_of(a) for a in accounts))
    result = OpResult()
    count = ctx.facts.count(texts.label("accounts_count"), len(accounts), step=ctx.step_id, event=accounts_ev)
    result.fact_ids.append(count.id)
    rows = []
    for acc, (bal, ev) in zip(accounts, balances, strict=True):
        fact = ctx.facts.money(
            texts.label("available_on", account=acc.title), bal.available, bal.currency, step=ctx.step_id, event=ev
        )
        result.fact_ids.append(fact.id)
        if bal.balance != bal.available:
            f2 = ctx.facts.money(
                texts.label("balance_on", account=acc.title), bal.balance, bal.currency, step=ctx.step_id, event=ev
            )
            result.fact_ids.append(f2.id)
        result.summary_lines.append(
            texts.t("step_results.get_balance", account=acc.title, available=format_money(bal.available, bal.currency))
        )
        rows.append(
            {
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
    result.brief = texts.t("operations.get_balances.brief", count=len(accounts))
    result.data_for_model = {"accounts": rows}
    result.summary_key = "answer"
    return result


OPERATION = Operation(
    name="get_balances",
    catalog_no=1,
    risk=RiskClass.READ,
    input_model=GetBalancesInput,
    handler=get_balances,
    description_for_model=(
        "Остатки и доступные суммы по счетам клиента. Вызывай, когда спрашивают, сколько денег, хватит ли, "
        "какой остаток. Без аргументов — все счета."
    ),
    section="accounts",
    example="Сколько у меня денег?",
)

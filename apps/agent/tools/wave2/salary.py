"""Операция 17: выплаты сотрудникам (DRAFT, кодом). «Как в прошлом месяце» — суммы прошлой выплаты из банка;
итог считает код в Decimal, банк сверяет его с суммой строк."""

from __future__ import annotations

import re

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    Z,
    bank_error_result,
    create_document_once,
    document_result,
    money,
    pick_account,
    remaining_line,
    wlabel,
    wlist,
    wt,
)
from apps.common.agent_response import Assumption
from apps.common.bank import BankError, BankErrorCode, DocumentDraftInput
from apps.common.money import Currency, q
from apps.common.operations import RiskClass


class SalaryInput(OpInput):
    period: str | None = Field(default=None, description="За какой месяц: «за ноябрь»; не названо — прошлый месяц")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")


def month_of(ctx: OpContext, phrase: str | None) -> tuple[str, str, str]:
    """(«2026-10», «октябрь 2026», фраза). Без фразы — прошлый месяц: зарплату платят за прошедший."""
    text = (phrase or "").strip() or wt("phrases.last_month")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
        year, month = int(text[:4]), int(text[5:])
    else:
        p = resolve_period(text, ctx.today)
        year, month, text = p.date_from.year, p.date_from.month, p.phrase
    name = f"{wlist('months')[month - 1]} {year}"
    return f"{year:04d}-{month:02d}", name, text


async def create_salary_payment(ctx: OpContext, args: SalaryInput) -> OpResult:
    result = OpResult()
    period, month_name, phrase = month_of(ctx, args.period)
    result.assumptions.append(Assumption(kind="period", text=wt("assumptions_salary.period", phrase=phrase,
                                                                 period=month_name)))  # fmt: skip
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_salary_payment", result)
    if isinstance(acc, OpResult):
        return acc
    employees, ev = await ctx.gw.tracked("list_employees")
    employees = [e for e in employees if e.salary > 0]
    if not employees:
        return bank_error_result(BankError(BankErrorCode.NOT_FOUND, details={"entity": "employee"}))
    step = ctx.step_id
    total = q(sum((e.salary for e in employees), Z))
    for e in employees:
        f = ctx.facts.money(wlabel("salary_line", employee=e.name), e.salary, step=step, event=ev)
        result.fact_ids.append(f.id)
        result.summary_lines.append(wt("steps.salary_line", employee=e.name, amount=money(e.salary)))
    bal, ev_bal = await ctx.gw.tracked("get_balance", acc.id)
    if bal.available < total:
        err = BankError(
            BankErrorCode.INSUFFICIENT_FUNDS,
            details={"available": f"{bal.available:.2f}", "required": f"{total:.2f}", "fee": "0.00"},
        )
        return bank_error_result(err, account=acc.title)
    items = [{"employee_id": e.id, "amount": f"{e.salary:.2f}"} for e in employees]
    draft = DocumentDraftInput(type="salary", from_account_id=acc.id, amount=total, currency=Currency.BYN,
                               details={"period": period, "items": items})  # fmt: skip
    try:
        doc = await create_document_once(ctx, "create_salary_payment", draft)
    except BankError as err:
        return bank_error_result(err, account=acc.title)
    f_cnt = ctx.facts.count(wlabel("employees_count"), len(items), step=step, event=ev)
    result.fact_ids.append(f_cnt.id)
    remaining_line(ctx, result, q(bal.available - (doc.total_debit or total)), doc=doc)
    brief = texts.t("operations.create_salary_payment.brief", amount=money(total), count=len(items),
                    period=month_name)  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_salary_payment",
    catalog_no=17,
    risk=RiskClass.DRAFT,
    input_model=SalaryInput,
    handler=create_salary_payment,
    description_for_model=(
        "Выплата зарплаты сотрудникам по суммам прошлой выплаты из банка («как в прошлом месяце»). "
        "Итог считает код, подтверждает человек кодом. Вызывай на «выплати зарплату как в прошлом месяце»."
    ),
    section="payments",
    wave=2,
    example="Выплати зарплату как в прошлом месяце",
    intent=(
        r"зарплат|зарплп|заробак|заработн\w+\s+плат|выплат\w*\s+сотрудник|аванс\w*\s+сотрудник|выплати\s+с"
        r"отрудник|(?<![а-я])зп(?![а-я])"
    ),
)

"""Платёж в банке из ТЗ: повторить прошлый или подготовить новый (DRAFT).

Операция решает то, чего в учебных банках нет, и говорит об этом человеку:
- у клиента несколько счетов — повтор идёт с того же счёта, что прошлый платёж, и счёт назван;
- денег на этом счёте не хватает — документ не готовится, названа точная нехватка и другой свой счёт, если он есть;
- у получателя несколько счетов (два в справочнике или в справочнике один, а в прошлых платежах другой) — вопрос
  с вариантами, помощник счёт не выбирает;
- получателя нет в справочнике — реквизиты из прошлого платежа, и сказано, из какого.

Сам документ создаёт общая операция `create_payment_draft`: те же проверки, тот же отпечаток, та же подпись человеком.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.ops.payment import CreatePaymentDraftInput, create_payment_draft
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import (
    HISTORY_FROM,
    Purse,
    T,
    assume,
    call_option,
    choose,
    gap,
    payee_tail,
    payments_to,
    purses,
    resolve_payee,
)
from apps.common.agent_response import Option
from apps.common.money import format_date, format_money, parse_amount
from apps.common.operations import RiskClass

NAME = "tz_payment"


class PaymentInput(OpInput):
    counterparty_id: str | None = Field(default=None, max_length=64, description="Контрагент или его счёт-вариант")
    query: str | None = Field(default=None, max_length=80, description="Как человек назвал контрагента")
    repeat: bool = Field(default=True, description="Повторить последний платёж этому контрагенту")
    amount: str | None = Field(default=None, max_length=20, description="Сумма, если человек её назвал")
    purpose: str | None = Field(default=None, max_length=210, description="Назначение, если человек его назвал")
    from_account_id: str | None = Field(default=None, max_length=64, description="Счёт списания, если выбран")


def _variant_label(v: dict[str, Any]) -> str:
    if v["source"] == "directory":
        return T("ask.payee_account.option_directory", acc=payee_tail(v["iban"]))
    paid = format_date(v["last_paid"]) if v.get("last_paid") else ""
    number = (v["document_ids"] or [""])[0]
    return T("ask.payee_account.option_document", acc=payee_tail(v["iban"]), number=number, date=paid)


def _source(found: list[Purse], wanted: str | None, repeat: bool, amount: Decimal | None) -> Purse | None:
    """Счёт списания: выбранный человеком; у повтора — счёт прошлого платежа; у нового платежа — свой счёт, на котором
    хватает денег (иначе первый свой)."""
    if wanted:
        named = next((p for p in found if p.acc.id == wanted), None)
        if named is not None and (repeat or named.listed):
            return named
    own = [p for p in found if p.listed]
    enough = [p for p in own if amount is not None and p.balance is not None and p.balance >= amount]
    return (enough or own or found or [None])[0]


async def tz_payment(ctx: OpContext, args: PaymentInput) -> OpResult:
    mine = args.model_dump(exclude_none=True)
    step = ctx.step_id
    result = OpResult()
    notes: list[str] = []

    await ctx.begin_phase("tz_payee")
    cp = await resolve_payee(ctx, NAME, args.counterparty_id, args.query, mine)
    if isinstance(cp, OpResult):
        await ctx.end_phase(cp.brief or T("phase.payee_asked"), "clarification" if cp.clarification else "ok")
        return cp
    variants, _ = await ctx.gw.tracked("payee_variants", cp.id)
    chosen = next((v for v in variants if v["counterparty_id"] == cp.id), None)
    await ctx.end_phase(T("phase.payee_accounts", counterparty=cp.name, count=str(len(variants))))

    await ctx.begin_phase("tz_sample")
    rows = await payments_to(ctx, cp, HISTORY_FROM, ctx.today)
    last = rows[0][0] if rows else None
    if args.repeat and last is None:
        line = T("pay.nothing_to_repeat", counterparty=cp.name)
        await ctx.end_phase(line)
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    said = parse_amount(args.amount) if args.amount else None
    amount: Decimal | None = said if said is not None else (last.amount if args.repeat and last is not None else None)
    purpose = args.purpose or (last.purpose if args.repeat and last is not None else None)
    if args.repeat and last is not None:
        notes.append(T("pay.sample", number=last.document_id or "", date=format_date(last.booked_at.date()),
                       amount=format_money(last.amount, last.currency)))  # fmt: skip
        await ctx.end_phase(notes[0])
    else:
        await ctx.end_phase(T("phase.new_payment"))

    # сначала деньги: если на счёте не хватает, спрашивать про счёт получателя незачем
    await ctx.begin_phase("tz_account")
    found = await purses(ctx)
    purse = _source(found, args.from_account_id or (last.account_id if last is not None else None), args.repeat, amount)
    if purse is None:
        line = T("money.no_accounts")
        await ctx.end_phase(line, "error")
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    if not purse.listed:
        notes.append(T("pay.account_mismatch", acc=purse.name))
        gap(result, "foreign_account", acc=purse.name)
    if amount is not None and purse.balance is not None and purse.balance < amount:
        lack = amount - purse.balance
        lines = [T("pay.short", acc=purse.name, balance=format_money(purse.balance), amount=format_money(amount),
                   lack=format_money(lack))]  # fmt: skip
        if not purse.listed:
            lines.append(T("pay.account_mismatch", acc=purse.name))
        f_bal = ctx.facts.money(T("label.balance", acc=purse.name), purse.balance, step=step, event=purse.event)
        f_amt = ctx.facts.money(T("label.payment_amount"), amount, step=step, event=rows[0][1] if rows else None,
                                source="bank" if said is None else "user")  # fmt: skip
        ctx.facts.money(T("label.lack"), lack, step=step, event=None, source="calc", derived_from=[f_amt.id, f_bal.id],
                        formula=f"{f_amt.id} − {f_bal.id}")  # fmt: skip
        others = [p for p in found if p.listed and p.acc.id != purse.acc.id and p.balance is not None and p.balance >= amount]
        await ctx.end_phase(lines[0], "error")
        if others:
            options: list[Option] = [
                call_option(i, T("ask.other_account.option", acc=p.name, balance=format_money(p.balance or 0)), NAME,
                            **{**mine, "counterparty_id": cp.id, "query": None, "from_account_id": p.acc.id})
                for i, p in enumerate(others, start=1)
            ]  # fmt: skip
            options.append(Option(id="cancel", label=T("ask.other_account.cancel"), payload={"action": "cancel"}))
            asked = choose(NAME, "other_account", options, acc=purse.name, lack=format_money(lack))
            asked.clarification.question = " ".join([*lines, asked.clarification.question])  # type: ignore[union-attr]
            asked.assumptions = result.assumptions
            return asked
        lines.append(T("pay.short_next"))
        short = OpResult(summary_lines=lines, summary_key="answer", keep_template=True, brief=lines[0], keep_lines=len(lines))
        short.assumptions = result.assumptions
        return short
    if purse.balance is None:
        notes.append(T("pay.balance_unknown", acc=purse.name))
        gap(result, "no_balance", acc=purse.name)
    notes.append(T("pay.from_account", acc=purse.name))
    await ctx.end_phase(T("pay.from_account", acc=purse.name))

    # счёт получателя: один — берём его; несколько — выбирает человек
    if chosen is None and len(variants) > 1:
        options = [
            call_option(i, _variant_label(v), NAME, **{**mine, "counterparty_id": v["counterparty_id"], "query": None,
                                                      "from_account_id": purse.acc.id})
            for i, v in enumerate(variants, start=1)
        ]  # fmt: skip
        asked = choose(NAME, "payee_account", options, counterparty=cp.name,
                       accounts=", ".join(payee_tail(v["iban"]) for v in variants))  # fmt: skip
        asked.assumptions = result.assumptions
        return asked
    chosen = chosen or variants[0]
    number = (chosen["document_ids"] or [""])[0]
    if not chosen["in_directory"]:
        # контрагента нет в справочнике банка: реквизиты — из прошлого платежа, и человек об этом знает
        notes.append(T("pay.from_history", counterparty=cp.name, number=number))
        assume(result, "requisites_from_document", counterparty=cp.name, number=number)
    elif chosen["source"] == "document":
        notes.append(T("pay.account_from_history", acc=payee_tail(chosen["iban"]), number=number))
    else:
        notes.append(T("pay.account_from_directory", acc=payee_tail(chosen["iban"])))
    gap(result, "no_fees")

    # дальше — общая операция платежа: проверки, документ в банке, карточка подписи
    ctx.session.resolved["counterparty_id"] = chosen["counterparty_id"]
    ctx.session.resolved["from_account_id"] = purse.acc.id
    if args.repeat and last is not None:
        # повтор: сумма и назначение — из прошлого платежа в банке, а не из слов просьбы («повтори последний…»)
        if not args.purpose:
            ctx.session.resolved["purpose_exact"] = (last.purpose or "")[:210]
        if said is None:
            ctx.session.resolved["amount"] = f"{last.amount:.2f}"
    made = await create_payment_draft(
        ctx,
        CreatePaymentDraftInput(
            counterparty_id=chosen["counterparty_id"],
            amount=f"{amount:.2f}" if amount is not None else None,
            purpose=purpose,
            from_account_id=purse.acc.id,
        ),
    )
    made.assumptions = [*result.assumptions, *made.assumptions]
    if made.document is not None:
        doc = made.document
        # полные реквизиты — из документа, который вернул банк, а не из просьбы: их и подпишет человек
        payee = doc.payee
        what = T("pay.what", number=doc.number, amount=format_money(doc.amount or 0, doc.currency),
                 counterparty=payee.name if payee else cp.name, acc=payee_tail(payee.iban if payee else chosen["iban"]),
                 bic=(payee.bic if payee else "") or chosen["bic"])  # fmt: skip
        said_for = T("pay.purpose", purpose=doc.fields.purpose if doc.fields else (purpose or ""))
        made.summary_lines = [T("pay.ready"), what, said_for, *notes, *made.summary_lines]
        made.keep_lines = max(made.keep_lines, len(notes) + 3)
    return made


OPERATION = Operation(
    name=NAME,
    catalog_no=56,
    risk=RiskClass.DRAFT,
    input_model=PaymentInput,
    handler=tz_payment,
    description_for_model=(
        "Подготовить платёж контрагенту в банке с несколькими счетами: повторить последний платёж или новый платёж "
        "на названную сумму. Счёт получателя и счёт списания уточняет вариантами. Ничего не отправляет."
    ),
    section="payments",
    example="Повтори последний платёж Бете",
    # слов-признаков (`intent`) у операции нет намеренно: в общий отбор «о чём просит человек» она не входит и на
    # другие банки не влияет — для банка из ТЗ её вызывает код (apps/agent/core/tz_route.py)
)

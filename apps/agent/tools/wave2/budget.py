"""Операция 19: платёж в бюджет (DRAFT, кодом). Сумма и получатель — строго из календаря обязательных платежей
банка, помощник их не вычисляет; банк сверяет их ещё раз по obligation_id.

Человек назвал другую сумму — готовим её, а не календарную: в ответе и в карточке сказано, сколько в календаре, и что
обязательство останется неоплаченным (круг проверяющих 2, п. 10)."""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

from pydantic import Field

from apps.agent import texts
from apps.agent.gateway.journaled import NOT_IN_API
from apps.agent.tools import repeats
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    check,
    clarify,
    create_payment_once,
    document_result,
    money,
    not_found,
    pick_account,
    wlabel,
    wt,
)
from apps.agent.tools.wave2.payments_common import after_balance, precheck_or_error
from apps.common.agent_response import Option
from apps.common.bank import BankError, BankErrorCode, PaymentDraftInput
from apps.common.money import Currency, format_date, parse_amount
from apps.common.operations import RiskClass

KIND_WORDS = (
    ("fszn", ("фсзн", "взнос", "соцстрах", "пенсион")),
    ("tax", ("налог", "подоходн", "имнс", "падаходн", "падатак", "падатк")),
)


class BudgetPaymentInput(OpInput):
    obligation_id: str | None = Field(default=None, description="Обязательный платёж obl_… из календаря")
    query: str | None = Field(default=None, description="Что оплатить словами: «подоходный за квартал», «ФСЗН»")
    amount: str | None = Field(default=None, description="Другая сумма, только если человек её назвал")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")


# в самой просьбе суммой считаем только число с «руб.»/BYN: «за 3 квартал 2026» — не сумма
SAID_SUM_RE = re.compile(
    r"(?<![\d.,№])\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|бел\w*\s*руб\w*|руб\w*|р\.?(?![а-яё]))"
    r"|(?<![\d.,№])\d[\d\s]*,\d{2}(?![\d.,])",  # «заплати фсзн 203,50»: копейки бывают только у суммы
    re.IGNORECASE,
)
# голое число рядом с налогом («подготовь налог 325») выбирает платёж из календаря, если он на эту сумму один
BARE_SUM_RE = re.compile(r"(?<![\d.,№])\d[\d ]*(?:[.,]\d{1,2})?(?![\d.,]*\s*(?:квартал|кв\.|год|г\.|числ|месяц))")


def _by_amount(found: list, message: str) -> list:
    """«Подготовь налог 325»: из подходящих — тот, у кого в календаре эта сумма. Таких нет или несколько — как было."""
    said = {parse_amount(m.strip()) for m in BARE_SUM_RE.findall(message or "") if m.strip()}
    hit = [o for o in found if o.amount in said]
    return hit if len(hit) == 1 else found


def _said_amount(ctx: OpContext, args: BudgetPaymentInput) -> Decimal | None | OpResult:
    """Сумма, которую назвал человек: ответом на вопрос («111»), поправкой или в самой просьбе («налог 200 рублей»)."""
    if not args.amount and not ctx.session.resolved.get("amount"):
        found = SAID_SUM_RE.findall(ctx.session.message or "")
        said = {parse_amount(re.sub(r"[^\d.,]", "", m).strip(".,")) for m in found}
        return said.pop() if len(said) == 1 else None
    return amount_of(ctx, args.amount, operation="create_budget_payment")


def select(obligations: list, query: str) -> list:
    """Отбор по словам человека: вид платежа (налог или ФСЗН) и совпавшие слова названия. Код, не модель."""
    low = (query or "").lower().replace("ё", "е")
    kinds = {k for k, words in KIND_WORDS if any(w in low for w in words)}
    rows = [o for o in obligations if not kinds or o.kind in kinds]
    stems = [w[:6] for w in low.replace(",", " ").split() if len(w) >= 5]

    def score(o) -> int:
        title = o.title.lower().replace("ё", "е")
        return sum(1 for s in stems if s in title)

    best = max((score(o) for o in rows), default=0)
    return [o for o in rows if score(o) == best] if best else rows


async def create_budget_payment(ctx: OpContext, args: BudgetPaymentInput) -> OpResult:
    result = OpResult()
    try:
        obligations, ev = await ctx.gw.tracked("list_obligations", ctx.today - timedelta(days=60),
                                               ctx.today + timedelta(days=120))  # fmt: skip
    except BankError as err:
        failed = bank_error_result(err)
        if (err.details or {}).get("reason") == NOT_IN_API and failed.error is not None:
            failed.error.next_text = texts.t("error_parts.no_calendar")  # обычный платёж — можно
        return failed
    open_ = [o for o in obligations if o.status != "paid"]
    wanted = ctx.session.resolved.get("obligation_id") or args.obligation_id
    if wanted:
        found = [o for o in open_ if o.id == wanted]
    else:
        found = select(open_, args.query or "")
    if not found:
        return not_found("obligation", args.query or "")
    if len(found) > 1 and not wanted:
        found = _by_amount(found, ctx.session.message)
    if len(found) > 1:
        options = [Option(id=f"o{i}", label=wt("clarify.obligation.option", obligation=o.title, amount=money(o.amount),
                                               due_date=format_date(o.due_date)), payload={"obligation_id": o.id})
                   for i, o in enumerate(found, start=1)]  # fmt: skip
        return clarify("other", "obligation", options, "create_budget_payment")
    obl = found[0]
    cp = await ctx.gw.get_counterparty(obl.recipient_id)
    ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_budget_payment", result)
    if isinstance(acc, OpResult):
        return acc
    step = ctx.step_id
    said = _said_amount(ctx, args)
    if isinstance(said, OpResult):
        return said
    amount = said or obl.amount
    f_obl = ctx.facts.text(wlabel("obligation"), obl.title, step=step, event=ev)
    f_amt = ctx.facts.money(texts.label("amount"), amount, step=step, event=ev, source="user" if said else "bank")
    f_due = ctx.facts.date(wlabel("due_date"), obl.due_date, step=step, event=ev)
    result.fact_ids += [f_obl.id, f_amt.id, f_due.id]
    if amount != obl.amount:
        f_cal = ctx.facts.money(wlabel("calendar_amount"), obl.amount, step=step, event=ev)
        result.fact_ids.append(f_cal.id)
        differs = check("calendar_amount", "warning", [f_cal.id], calendar=money(obl.amount), amount=money(amount))
        result.checks.append(differs)
        result.summary_lines.append(differs.text)
    # с другой суммой банк платёж с календарём не свяжет: обязательство остаётся открытым, и это сказано
    link = obl.id if amount == obl.amount else None
    draft = PaymentDraftInput(from_account_id=acc.id, counterparty_id=cp.id, amount=amount, currency=Currency.BYN,
                              purpose=obl.title[:210], obligation_id=link)  # fmt: skip
    checked = await precheck_or_error(ctx, draft, acc, cp, result)
    if isinstance(checked, OpResult):
        return checked
    pre, _ = checked
    try:
        doc = await create_payment_once(ctx, "create_budget_payment", draft)
    except BankError as err:
        if err.code is not BankErrorCode.DUPLICATE_SUSPECTED:
            return bank_error_result(err, counterparty=cp.name)
        found_doc = await repeats.same_or_error(ctx, err, result, cp_id=cp.id, counterparty=cp.name, account_id=acc.id,
                                                amount=amount, purpose=draft.purpose)  # fmt: skip
        if isinstance(found_doc, OpResult):
            return found_doc
        doc = found_doc
    after_balance(ctx, pre, result, doc)
    key = "brief" if link else "brief_said"
    brief = texts.t(f"operations.create_budget_payment.{key}", obligation=obl.title, amount=money(amount),
                    counterparty=cp.name)  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_budget_payment",
    catalog_no=19,
    risk=RiskClass.DRAFT,
    input_model=BudgetPaymentInput,
    handler=create_budget_payment,
    description_for_model=(
        "Платёж в бюджет или ФСЗН по календарю обязательных платежей банка: сумму и реквизиты берёт код из "
        "календаря, сам ничего не рассчитывай. Вызывай на «заплати подоходный за квартал», «оплати ФСЗН»."
    ),
    section="budget",
    wave=2,
    example="Заплати подоходный за квартал",
    intent=(
        r"(заплати|оплати|уплати|перечисли|закинь|заплаци|аплаци)\w*\s+(\w+\s+)?(налог|подоходн|падаходн|п"
        r"адатак|взнос|фсзн|имнс|в\s+бюджет)|в\s+налогов"
        r"|(?:(?:подготовь|приготовь|сделай|оформи|создай|падрыхтуй|зраби)(?:те|це)?"
        r"|(?:нужно|надо|нада|хочу|можешь|можете|помоги|помогите|трэба)\s+(?:мне\s+|пожалуйста\s+)?"
        r"(?:подготовить|приготовить|оформить|создать|сделать))\s+(?:(?:мне|нам|пожалуйста|сразу|сейчас|еще|и|тогда|"
        r"заодно|плат[её]ж|плат[её]жку|оплату|перечисление|на|за|по|в|этот|мой|наш|ближайший|обязательный)\s+){0,3}"
        r"(?:налог(?:а|и|у|ов|ами?|ом)?|подоходн\w*|падаходн\w*|падатак|падатки|взнос\w*|фсзн|имнс)(?![а-я])"
        r"(?!\s+(?:на|в|по)\s+(?:депозит|вклад|кредит|уставн))"
    ),
)

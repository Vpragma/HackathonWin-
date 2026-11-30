"""Черновики «Деньги под контролем» (docs/10): досрочное погашение кредита, заявка на карту, смена пакета услуг.

Операции только готовят документ: проверки и числа — у банка, подпись — у человека. Модуля подтверждения
и `SigningGateway` здесь нет.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.money.common import dec, fact_count, fact_date, fact_money, mlabel, money, mt, short_title
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    create_document_once,
    document_result,
    funds_or_error,
    remaining_line,
)
from apps.common.agent_response import ErrorInfo, Option
from apps.common.bank import BankError, BankErrorCode, DocumentDraftInput
from apps.common.bank_money import EarlyRepaymentPreview, Loan
from apps.common.money import format_date
from apps.common.operations import RiskClass

D = Decimal
Mode = Literal["reduce_payment", "reduce_term", "full"]
LOAN_REASONS = ("below_minimum", "above_balance", "loan_overdue", "full_amount", "closed")


def loan_error(err: BankError, loan: Loan | None = None) -> OpResult:
    """Отказ банка по досрочному погашению — своими словами: что не так и что можно сделать."""
    reason = str((err.details or {}).get("reason") or "")
    if err.code is not BankErrorCode.INVALID_REQUISITES or reason not in LOAN_REASONS:
        return bank_error_result(err)
    d = err.details or {}
    values = {
        "min_amount": money(dec(d["min_amount"])) if d.get("min_amount") else (money(loan.min_early) if loan else ""),
        "balance": money(dec(d["balance"])) if d.get("balance") else (money(loan.balance) if loan else ""),
        "amount": money(dec(d["amount"])) if d.get("amount") else "",
    }
    base = f"money.loan_errors.{reason}"
    return OpResult(status="error", error=ErrorInfo(
        code=err.code.value, what=texts.t(f"{base}.what", **values), why=texts.t(f"{base}.why", **values),
        done=[texts.t("money.loan_errors.done")], next_text=texts.t(f"{base}.next", **values), field="amount",
    ))  # fmt: skip


def _preview_facts(ctx: OpContext, pv: EarlyRepaymentPreview, ev: str | None) -> list[str]:
    facts = [
        fact_money(ctx, mlabel("early_saved", mode=mt(f"loan.modes.{pv.mode}")), pv.saved, ev),
        fact_money(ctx, mlabel("payment_before"), pv.payment_before, ev),
        fact_money(ctx, mlabel("payment_after", mode=mt(f"loan.modes.{pv.mode}")), pv.payment_after, ev),
        fact_date(ctx, mlabel("last_due_before"), pv.last_due_before, ev),
        fact_date(ctx, mlabel("last_due_after", mode=mt(f"loan.modes.{pv.mode}")), pv.last_due_after, ev),
        fact_money(ctx, mlabel("loan_balance_after"), pv.balance_after, ev),
    ]
    return [f.id for f in facts]


async def _affordable(ctx: OpContext, account, loan: Loan, full: Decimal) -> OpResult | None:  # noqa: ANN001
    """На полное погашение не хватает, а на часть — да: вопрос с вариантом «на сколько хватает» вместо голого отказа."""
    bal, ev = await ctx.gw.tracked("get_balance", account.id)
    part = min(bal.available, loan.balance)
    if part < loan.min_early:
        return None
    f_av = fact_money(ctx, texts.label("available_on", account=account.title), bal.available, ev)
    f_short = ctx.facts.money(texts.label("shortfall"), full - bal.available, step=ctx.step_id, event=ev, source="calc")
    f_full = ctx.facts.money(texts.label("total"), full, step=ctx.step_id, event=ev, source="calc")
    ctx.facts.money(texts.label("amount"), part, step=ctx.step_id, event=ev, source="calc")
    question = mt("loan.partial.question", shortfall=money(full - bal.available), amount=money(full), available=money(bal.available))
    out = OpResult(status="clarification", brief=question, fact_ids=[f_av.id, f_short.id, f_full.id])
    out.clarification = Clarification(
        topic="amount", question=question, reason=mt("loan.partial.why"), operation="create_loan_repayment",
        options=[
            Option(id="o1", label=mt("loan.partial.option", amount=money(part)), payload={"amount": f"{part:.2f}", "mode": "reduce_term"}),
            Option(id="o2", label=mt("loan.partial.leave"), payload={"action": "cancel"}),
        ],
    )  # fmt: skip
    return out


class LoanRepaymentInput(OpInput):
    amount: str | None = Field(default=None, description="Сумма досрочного платежа, как написал человек: «2 000»")
    mode: Mode | None = Field(
        default=None,
        description="Что сделать с графиком: reduce_payment — уменьшить платёж, reduce_term — сократить срок, "
        "full — погасить полностью. Человек не сказал — не выбирай: операция спросит с расчётом по обоим вариантам",
    )


def card_accusative(title: str) -> str:
    """«Бизнес-карта «Поездки»» → «бизнес-карту «Поездки»»: заявка — на что (без склейки «на карту Бизнес-карта»)."""
    words = title.strip().split(" ", 1)
    head, rest = words[0], (words[1] if len(words) > 1 else "")
    low = head.lower()
    if low.endswith("карта"):
        return (low[:-1] + "у " + rest).strip()
    return f"карту {title.strip()}"


async def create_loan_repayment(ctx: OpContext, args: LoanRepaymentInput) -> OpResult:
    result = OpResult(keep_template=True)
    loans, ev = await ctx.gw.tracked("list_loans")
    loan = next((x for x in loans if x.status == "active"), None)
    if loan is None:
        return OpResult(status="error", error=ErrorInfo(
            code=BankErrorCode.NOT_FOUND.value, what=mt("loan_errors.no_loan.what"), why=mt("loan_errors.no_loan.why"),
            done=[mt("loan_errors.done")], next_text=mt("loan_errors.no_loan.next")))  # fmt: skip
    mode = ctx.session.resolved.get("mode") or args.mode
    f_bal = fact_money(ctx, mlabel("loan_balance"), loan.balance, ev)
    result.fact_ids.append(f_bal.id)
    if mode == "full":
        try:
            quote, ev_q = await ctx.gw.tracked("quote_full_repayment", loan.id)
        except BankError as err:
            return loan_error(err, loan)
        accounts, _ = await ctx.gw.tracked("list_accounts")
        account = next((a for a in accounts if a.id == loan.account_id), None)
        if account is not None:
            left = await funds_or_error(ctx, account, quote.amount, result)
            if isinstance(left, OpResult):
                part = await _affordable(ctx, account, loan, quote.amount)
                return part if part is not None else left
        f_int = fact_money(ctx, mlabel("full_interest"), quote.interest, ev_q)
        f_on = fact_date(ctx, mlabel("full_on"), quote.on, ev_q)
        result.fact_ids += [f_int.id, f_on.id]
        try:
            doc = await create_document_once(ctx, "create_loan_repayment", DocumentDraftInput(
                type="loan_repayment", details={"loan_id": loan.id, "mode": "full"}))  # fmt: skip
        except BankError as err:
            return loan_error(err, loan)
        result.summary_lines.append(mt("loan.full_ready", amount=money(quote.amount), on=format_date(quote.on),
                                       balance=money(quote.balance), interest=money(quote.interest)))  # fmt: skip
        if account is not None and not isinstance(left, OpResult):
            remaining_line(ctx, result, left)
        return document_result(ctx, result, doc, texts.t("operations.create_loan_repayment.brief",
                                                         amount=money(quote.amount)))  # fmt: skip
    amount = amount_of(ctx, args.amount, operation="create_loan_repayment")
    if isinstance(amount, OpResult):
        return amount
    if amount is None:
        f_min = fact_money(ctx, mlabel("loan_min_early"), loan.min_early, ev)
        question = mt("loan.ask_amount.question", min_amount=money(loan.min_early), balance=money(loan.balance))
        result = OpResult(status="clarification", brief=question, fact_ids=[f_bal.id, f_min.id])
        result.clarification = Clarification(
            topic="amount", question=question, reason=mt("loan.ask_amount.why"), operation="create_loan_repayment",
            options=[
                Option(id="o1", label=mt("loan.ask_amount.option_full"), payload={"mode": "full"}),
                Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"}),
            ],
        )  # fmt: skip
        return result
    if mode not in ("reduce_payment", "reduce_term"):
        try:
            pay, ev1 = await ctx.gw.tracked("preview_early_repayment", loan.id, amount, "reduce_payment")
            term, ev2 = await ctx.gw.tracked("preview_early_repayment", loan.id, amount, "reduce_term")
        except BankError as err:
            return loan_error(err, loan)
        # сумма — из слов человека: в вопросе она тоже факт, а не число «из воздуха»
        f_amount = ctx.facts.money(mlabel("early_amount"), amount, step=ctx.step_id, event=None, source="user")
        fact_ids = [f_bal.id, f_amount.id, *_preview_facts(ctx, pay, ev1), *_preview_facts(ctx, term, ev2)]
        f_cnt = fact_count(ctx, mlabel("loan_payments_left"), loan.payments_left, ev)
        fact_ids.append(f_cnt.id)
        question = mt("loan.ask_mode.question", amount=money(amount))
        options = [
            Option(id="o1", payload={"mode": "reduce_payment"}, label=mt(
                "loan.ask_mode.option_payment", after=money(pay.payment_after), before=money(pay.payment_before),
                saved=money(pay.saved), last=format_date(pay.last_due_after))),
            Option(id="o2", payload={"mode": "reduce_term"}, label=mt(
                "loan.ask_mode.option_term", after=format_date(term.last_due_after),
                before=format_date(term.last_due_before), saved=money(term.saved),
                payment=money(term.payment_after))),
        ]  # fmt: skip
        out = OpResult(status="clarification", brief=question, fact_ids=fact_ids)
        out.clarification = Clarification(topic="reference", question=question, reason=mt("loan.ask_mode.why"),
                                          options=options, operation="create_loan_repayment")  # fmt: skip
        return out
    accounts, _ = await ctx.gw.tracked("list_accounts")
    account = next((a for a in accounts if a.id == loan.account_id), None)
    left: Decimal | OpResult | None = None
    if account is not None:
        left = await funds_or_error(ctx, account, amount, result)
        if isinstance(left, OpResult):
            return left
    try:
        doc = await create_document_once(ctx, "create_loan_repayment", DocumentDraftInput(
            type="loan_repayment", amount=amount, details={"loan_id": loan.id, "mode": mode}))  # fmt: skip
    except BankError as err:
        return loan_error(err, loan)
    d = doc.details
    ev_doc = ctx.gw.last_event_id
    saved = dec(d["saved"])
    f_saved = fact_money(ctx, mlabel("early_saved", mode=mt(f"loan.modes.{mode}")), saved, ev_doc)
    result.fact_ids.append(f_saved.id)
    if mode == "reduce_payment":
        before, after = dec(d["payment_before"]), dec(d["payment_after"])
        label = mlabel("payment_after", mode=mt(f"loan.modes.{mode}"))
        result.fact_ids += [fact_money(ctx, mlabel("payment_before"), before, ev_doc).id,
                            fact_money(ctx, label, after, ev_doc).id]  # fmt: skip
        result.summary_lines.append(mt("loan.ready_payment", amount=money(amount), after=money(after),
                                       before=money(before), saved=money(saved)))  # fmt: skip
    else:
        before_d, after_d = date.fromisoformat(d["last_due_before"]), date.fromisoformat(d["last_due_after"])
        label = mlabel("last_due_after", mode=mt(f"loan.modes.{mode}"))
        result.fact_ids += [fact_date(ctx, mlabel("last_due_before"), before_d, ev_doc).id,
                            fact_date(ctx, label, after_d, ev_doc).id]  # fmt: skip
        result.summary_lines.append(mt("loan.ready_term", amount=money(amount), after=format_date(after_d),
                                       before=format_date(before_d), saved=money(saved)))  # fmt: skip
    if isinstance(left, Decimal):
        remaining_line(ctx, result, left)
    return document_result(ctx, result, doc, texts.t("operations.create_loan_repayment.brief", amount=money(amount)))


LOAN_REPAYMENT = Operation(
    name="create_loan_repayment",
    catalog_no=42,
    risk=RiskClass.DRAFT,
    input_model=LoanRepaymentInput,
    handler=create_loan_repayment,
    description_for_model=(
        "Черновик досрочного погашения кредита. Не сказано, уменьшить платёж или сократить срок, — операция сама "
        "спросит с расчётом экономии по обоим вариантам. Полное погашение — mode=full, сумму на дату даёт банк. "
        "Подписывает только человек, кодом. «Внеси досрочно 2 000», «погаси кредит полностью»."
    ),
    section="products",
    wave=2,
    example="Внеси досрочно 2 000",
    intent=(
        r"досрочн|датэрмин|(погас|погаш|пагас|пагаш|закро|закры)\w*\s+.{0,30}(кредит|крэды|долг(?!\w*\s+(?:перед|поставщик)))|(кредит|к"
        r"рэды)\w*\s+.{0,20}(погас|погаш|закро|закры)"
    ),
)


# --- заявка на карту --------------------------------------------------------------------------------------------------
class OrderCardInput(OpInput):
    product: str | None = Field(
        default=None, description="Какая карта: название («Поездки») или cardp_…; не названа — лучшая по расчёту"
    )


def _norm(text: str) -> str:
    return (text or "").lower().replace("ё", "е").strip(" «»\"'.,")


def named_by_human(ctx: OpContext, items: list[tuple[str, str]]) -> list[str]:
    """Какую вещь из каталога назвал человек в этой реплике — по имени или части имени, в любом падеже; «не дорогу, а
    обед» — «Обед». Названное человеком сильнее того, что передала модель (docs/19, пункт 4)."""
    from apps.agent.core import products
    from apps.agent.core.dialog import after_negation
    from apps.agent.core.references import named_in

    said = ctx.session.message or ""
    key = products.chosen(said, items)
    return [key] if key is not None else named_in(after_negation(said), items)


# «самую выгодную», «её», «эту», «которую советуешь», «выбери сам» — какую именно, человек сказал; иначе карту не угадываем
ANY_CARD_RE = re.compile(
    r"выгодн|лучш|посовет|совету|рекоменд|подбер|подходящ|люб[уо]|на\s+тво[её]|на\s+ваш|сам[аи]?\s+(?:выбер|реш)|выбери\s+сам|"
    r"(?<![а-яё])(?:её|ее|эту|ту|такую|первую|вторую|третью|последнюю|яе|гэту|найлепш\w*)(?![а-яё])|кэшб|кешб|возврат",
    re.IGNORECASE,
)


async def order_card(ctx: OpContext, args: OrderCardInput) -> OpResult:
    result = OpResult(keep_template=True)
    products, ev = await ctx.gw.tracked("list_card_products")
    wanted = ctx.session.resolved.get("product_id") or args.product
    chosen = bool(ctx.session.resolved.get("product_id"))
    named = [] if chosen else named_by_human(ctx, [(p.id, p.title) for p in products])
    if len(named) == 1 and wanted != named[0]:
        # человек назвал карту («подключи дорогу») — она и берётся, что бы ни советовал помощник и ни передала модель
        ctx.log.emit("policy_check", "policy", tool="named_by_human", step=ctx.step_id, status="warning",
                     input={"asked": named[0], "model": str(args.product or "")},
                     result_brief="карту назвал человек: рекомендация в выборе не участвует")  # fmt: skip
        wanted = named[0]
    product = None
    if wanted:
        low = _norm(str(wanted))
        product = next((p for p in products if p.id == wanted), None)
        if product is None:
            # сравниваем с именем в кавычках («Поездки»): слова «бизнес-карта» есть у всех карт каталога
            words = [w.strip("«»\"'.,") for w in low.split()]
            found = [p for p in products
                     if any(len(w) > 3 and w[:5] in _norm(short_title(p.title)) for w in words)]  # fmt: skip
            if len(found) == 1:
                product = found[0]
        if product is None:
            options = [Option(id=f"o{i}", label=p.title, payload={"product_id": p.id})
                       for i, p in enumerate(products, start=1)]  # fmt: skip
            question = mt("cards.ask_product.question")
            return OpResult(status="clarification", brief=question, clarification=Clarification(
                topic="reference", question=question, reason=mt("cards.ask_product.why"), options=options,
                operation="order_card"))  # fmt: skip
    elif (ctx.session.message or "").strip() and not ANY_CARD_RE.search(ctx.session.message or ""):
        # «хочу, чтобы сотрудник сам мог оформить карту»: какую карту, не сказано — спрашиваем, а не выбираем за человека
        options = [Option(id=f"o{i}", label=p.title, payload={"product_id": p.id}) for i, p in enumerate(products, start=1)]
        question = mt("cards.ask_product.question")
        return OpResult(status="clarification", brief=question, clarification=Clarification(
            topic="reference", question=question, reason=mt("cards.ask_product.why"), options=options,
            operation="order_card"))  # fmt: skip
    else:
        rep, ev_rep = await ctx.gw.tracked("get_cashback_report", 6)
        best = rep.offers[0] if rep.offers else None
        if best is None:
            return bank_error_result(BankError(BankErrorCode.NOT_FOUND, details={"entity": "card_product"}))
        product = best.product
        f_year = fact_money(ctx, mlabel("card_net_year", card=product.title), best.net_year, ev_rep)
        f_months = fact_count(ctx, mlabel("cashback_months"), rep.months, ev_rep)
        result.fact_ids += [f_year.id, f_months.id]
        from apps.common.agent_response import Assumption

        result.assumptions.append(Assumption(kind="other", fact_ids=[f_year.id], text=mt(
            "cards.assumption_best", card=product.title, year=money(best.net_year), months=rep.months)))  # fmt: skip
    f_fee = fact_money(ctx, mlabel("card_monthly_fee", card=product.title), product.monthly_fee, ev)
    result.fact_ids.append(f_fee.id)
    try:
        doc = await create_document_once(ctx, "order_card", DocumentDraftInput(
            type="request", details={"kind": "card_order", "product_id": product.id}))  # fmt: skip
    except BankError as err:
        return bank_error_result(err)
    card_acc = card_accusative(product.title)
    result.summary_lines.append(mt("cards.order_ready", card_acc=card_acc, fee=money(product.monthly_fee)))
    return document_result(ctx, result, doc, texts.t("operations.order_card.brief", card_acc=card_acc))


ORDER_CARD = Operation(
    name="order_card",
    catalog_no=43,
    risk=RiskClass.DRAFT,
    input_model=OrderCardInput,
    handler=order_card,
    description_for_model=(
        "Черновик заявки на бизнес-карту из каталога банка. Карта не названа — берётся самая выгодная по расчёту "
        "возврата, это будет сказано. Заявку отправляет только человек. «Оформи карту „Поездки“», «закажи эту карту»."
    ),
    section="products",
    wave=2,
    example="Оформи карту «Поездки»",
    intent=(
        r"(оформи|оформить|закажи|заказать|замов|подключи|хочу)\w*\s+.{0,40}карт|карт\w*\s+.{0,30}(оформи|"
        r"закажи)"
    ),
)


def payment_fee_text(p) -> str:
    """Комиссия пакета за платёж в другой банк: твёрдая сумма или «0,2 % от суммы, от 0,90 до 15,00 BYN»."""
    return p.payment_text or money(p.payment_fee)


# --- смена пакета услуг -----------------------------------------------------------------------------------------------
class ChangePlanInput(OpInput):
    plan: str | None = Field(default=None, description="Пакет услуг: название («Лёгкий») или plan_…")


def _fee_fact(ctx: OpContext, p, ev):
    label = mlabel("plan_payment_fee", plan=p.title)
    if p.payment_text:
        return ctx.facts.text(label, p.payment_text, step=ctx.step_id, event=ev, raw=f"{p.payment_percent}")
    return fact_money(ctx, label, p.payment_fee, ev)


async def change_tariff_plan(ctx: OpContext, args: ChangePlanInput) -> OpResult:
    result = OpResult(keep_template=True)
    plans, ev = await ctx.gw.tracked("list_tariff_plans")
    wanted = ctx.session.resolved.get("plan_id") or args.plan
    named = named_by_human(ctx, [(p.id, p.title) for p in plans]) if not ctx.session.resolved.get("plan_id") else []
    if len(named) == 1:
        wanted = named[0]  # пакет назвал человек
    plan = None
    if wanted:
        low = _norm(str(wanted))
        plan = next((p for p in plans if p.id == wanted or _norm(p.title) == low or _norm(p.title)[:4] in low), None)
    others = [p for p in plans if not p.current]
    if plan is None or plan.current:
        options = [Option(id=f"o{i}", payload={"plan_id": p.id}, label=mt(
            "plans.option", plan=p.title, fee=money(p.monthly_fee), payment_fee=payment_fee_text(p)))
            for i, p in enumerate(others, start=1)]  # fmt: skip
        fact_ids = []
        for p in others:
            fact_ids.append(fact_money(ctx, mlabel("plan_monthly_fee", plan=p.title), p.monthly_fee, ev).id)
            fact_ids.append(_fee_fact(ctx, p, ev).id)
        unknown = plan is None and bool(args.plan) and not ctx.session.resolved.get("plan_id")
        key = "question_current" if plan is not None else "question_unknown" if unknown else "question"
        question = mt(f"plans.ask.{key}", plan=plan.title if plan else str(args.plan or "").capitalize())
        out = OpResult(status="clarification", brief=question, fact_ids=fact_ids)
        out.clarification = Clarification(topic="reference", question=question, reason=mt("plans.ask.why"),
                                          options=options, operation="change_tariff_plan")  # fmt: skip
        return out
    f_fee = fact_money(ctx, mlabel("plan_monthly_fee", plan=plan.title), plan.monthly_fee, ev)
    f_pay = _fee_fact(ctx, plan, ev)
    result.fact_ids += [f_fee.id, f_pay.id]
    try:
        doc = await create_document_once(ctx, "change_tariff_plan", DocumentDraftInput(
            type="request", details={"kind": "tariff_change", "plan_id": plan.id}))  # fmt: skip
    except BankError as err:
        return bank_error_result(err)
    result.summary_lines.append(mt("plans.ready", plan=plan.title, fee=money(plan.monthly_fee),
                                   payment_fee=payment_fee_text(plan)))  # fmt: skip
    return document_result(ctx, result, doc, texts.t("operations.change_tariff_plan.brief", plan=plan.title))


CHANGE_PLAN = Operation(
    name="change_tariff_plan",
    catalog_no=44,
    risk=RiskClass.DRAFT,
    input_model=ChangePlanInput,
    handler=change_tariff_plan,
    description_for_model=(
        "Черновик заявки на смену пакета услуг банка. Пакет не назван — операция спросит с ценами. Заявку "
        "отправляет только человек. «Смени пакет услуг на „Лёгкий“»."
    ),
    section="products",
    wave=2,
    example="Смени пакет услуг на «Лёгкий»",
    intent=(
        r"(смени|сменить|поменя|перейди|перейти|переведи|подключи|змяни)\w*\s+.{0,40}пакет|пакет\w*\s+.{0,"
        r"30}(смени|поменя|подключи)"
    ),
)

DRAFT_OPERATIONS = [LOAN_REPAYMENT, ORDER_CARD, CHANGE_PLAN]

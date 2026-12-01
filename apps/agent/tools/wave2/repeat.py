"""Операция 13: повтор платежа и шаблоны (DRAFT). Образец — шаблон банка или последний платёж получателю
за названный период; сумму и назначение берём из образца, не придумываем. Платёж — обычное поручение кодом.

Назначение прошлого платежа в новый дословно не идёт: у ежемесячного — следующий период, иначе — без номера счёта, даты,
месяца и суммы НДС (`corrections.again_purpose`); ничего не осталось — вопрос «за что?». Второй раз за тот же месяц —
предупреждение (`tools/repeats.py`). «Повтори последний платёж» — самый поздний по дате, без вопроса «кому»."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи и тексты

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.core import purposes
from apps.agent.core.corrections import again_purpose, without_vat_sum
from apps.agent.core.references import spoken
from apps.agent.llm.base import ToolCall
from apps.agent.tools import conditions, repeats
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.doc_number import by_number
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    clarify,
    clarify_amount,
    clarify_purpose,
    create_payment_once,
    document_result,
    money,
    payee_by_category,
    period_assumption,
    period_of,
    pick_account,
    resolve_counterparty,
    wt,
)
from apps.agent.tools.wave2.lists import list_templates
from apps.agent.tools.wave2.payments_common import after_balance, precheck_or_error
from apps.common.agent_response import Assumption, Check, Option
from apps.common.bank import Account, BankError, BankErrorCode, PaymentDraftInput, Transaction
from apps.common.money import Currency, format_date, parse_amount
from apps.common.operations import RiskClass

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

NAME = "repeat_payment"
INVOICE_RE = re.compile(r"сч[её]т\w*\s*№", re.IGNORECASE)
# не платёж контрагенту: комиссия, перевод себе, зарплата, кредит, налоги и взносы — их готовят другие операции
NOT_PAYEE = frozenset({"bank_fee", "personal_income", "own_transfer", "salary", "loan", "tax", "fszn"})
_SUM = r"(?:(?:но|только|лишь|а|уже)\s+)*(?:на\s+)?\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|руб\w*|р\.?)?"
# «…, но 90», «на 90 рублей», «только 90»: сумма нового платежа словами человека
OTHER_SUM_RE = re.compile(r"(?<![а-я])(?:на|но|только|лишь|всего|сумм\w*)\s+(?:на\s+|сумм\w*\s+)?\d[\d\s]*(?:[.,]\d{1,2})?(?!\s*\d|[.:])")
# «повтори последний платёж», «ещё раз прошлый перевод», «паўтары апошні плацеж» — и больше в реплике ничего
LAST_RE = re.compile(
    r"(?:(?:пожалуйста|давай(?:те)?|ну|а|и|мне|плиз|можешь|можно|нужно|надо|хочу|теперь|тогда)[\s,]+)*"
    r"(?:повтор\w*|продублир\w*|дублир\w*|паутар\w*|(?:сделай|отправь|проведи|подготовь)(?:те)?(?:\s+(?:еще\s+раз|снова|опять|заново))?|"
    r"(?:еще|яшчэ)\s+раз)\s+(?:мне\s+|мой\s+|самый\s+|самы\s+)*(?:последн|крайн|прошл|предыдущ|апошн|папярэдн)\w*\s+(?:мой\s+)?"
    r"(?:платеж|перевод|оплат|плацеж|пераказ)\w*(?:[\s,]+(?:пожалуйста|плиз|пж|еще\s+раз|снова|заново|опять|яшчэ\s+раз|" + _SUM + r"))*[\s.!]*"
)


class RepeatPaymentInput(OpInput):
    action: Literal["create", "list"] = Field(
        default="create", description="create — повторить платёж, list — показать шаблоны платежей"
    )
    counterparty_id: str | None = Field(default=None, description="Получатель cp_… или название/метка")
    period: str | None = Field(default=None, description="Когда был образец: «в октябре», «в прошлом месяце»")
    template_id: str | None = Field(default=None, description="Шаблон tpl_…, если человек назвал шаблон")
    amount: str | None = Field(default=None, description="Другая сумма, только если человек её назвал")
    category: Literal["rent", "supplier", "salary", "tax", "fszn", "other"] | None = Field(
        default=None, description="Что повторить, если получатель не назван: rent — аренда"
    )
    last: bool = Field(
        default=False, description="Самый последний платёж по дате: человек сказал «последний платёж» и никого не назвал"
    )
    purpose: str | None = Field(
        default=None, max_length=210, description="Другое назначение, только если человек его назвал"
    )
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")
    document_number: str | None = Field(
        default=None,
        max_length=12,
        description="Повторить документ № N (например, отклонённый): получатель, сумма и назначение — из него, "
        "счёт получателя — нынешний из справочника",
    )


# «сделай ещё один такой же платёж», «ещё такой же», «то же самое ещё раз» следом за карточкой — о ней, а не о прошлом платеже
SAME_CARD_RE = re.compile(
    r"(?:(?:пожалуйста|давай(?:те)?|ну|а|и|мне|плиз|можешь|можно|нужно|надо|нужен|хочу|теперь|тогда)[\s,]+)*"
    r"(?:(?:сделай|подготовь|создай|оформи|отправь|проведи|заплати|оплати|повтори|зрабі|зраби)(?:те)?\s+)?"
    r"(?:(?:мне|еще|яшчэ|один|раз|точно)\s+){0,4}"
    r"(?:так(?:ой|ую|ое|и)\s+(?:же|жа|самы)|то\s+же\s+самое|тое\s+ж)(?:\s+(?:платеж|перевод|документ|плацеж|еще\s+раз|один|раз))*[\s.!]*"
)


def _same_as_card(run: Run) -> str:
    """Номер только что подготовленного платежа, если просят ещё один такой же; иначе пусто."""
    last, ask = run.session.last_draft_call, run.session.last_ask
    if last is None or ask is None or not 1 <= run.turn - ask.turn <= 2 or last[2] not in ("create_payment_draft", NAME):
        return ""
    return str(last[1]) if SAME_CARD_RE.fullmatch(spoken(run.message).strip()) else ""


async def route(run: Run) -> None:
    """«Повтори последний платёж» — без имени и без модели: какой платёж последний, решает дата в выписке."""
    text = run.message
    if run.resume_call is None and not run.code_calls and (number := _same_as_card(run)):
        run.resume_call = ToolCall(id=f"code_{run.turn}", name=NAME, arguments={"document_number": number})
        run.allowed_drafts = {NAME}
        return
    if run.resume_call is not None or run.code_calls or not LAST_RE.fullmatch(spoken(text).strip()):
        return
    from apps.agent.core import intent, payees

    try:
        if payees.mentions(text, await payees.book(run)):
            return
    except BankError:
        return
    args: dict[str, Any] = {"last": True}
    said = [a for a in intent.user_amounts(text) if a > 0]
    if len(said) == 1:
        args["amount"] = f"{said[0]:.2f}"
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=NAME, arguments=args)
    run.allowed_drafts = {NAME}


async def _last_payment(
    ctx: OpContext, acc: Account, result: OpResult
) -> tuple[Transaction | None, Transaction | None]:
    """Самый поздний платёж контрагенту и платёж в бюджет, если он был позже: его пропустили, и это надо сказать. Позже
    был перевод себе — говорим в допущениях."""
    rows, ev = await ctx.gw.tracked("list_transactions", acc.id, ctx.today - timedelta(days=repeats.HISTORY_DAYS),
                                    ctx.today, direction="debit", limit=1000)  # fmt: skip
    skipped = False
    budget: Transaction | None = None  # позже был платёж в бюджет: говорим, почему образцом взят не он
    for t in sorted((t for t in rows if t.counterparty_id), key=lambda t: t.booked_at, reverse=True):
        if t.category in NOT_PAYEE:
            skipped = skipped or t.category != "bank_fee"
            budget = budget or (t if t.category in ("tax", "fszn") else None)
            continue
        cp = await ctx.gw.get_counterparty(str(t.counterparty_id))
        if cp.kind == "budget":
            skipped = True
            budget = budget or t
            continue
        if budget is not None:
            ctx.facts.date(texts.label("transaction_date"), budget.booked_at.date(), step=ctx.step_id, event=ev)
            ctx.facts.money(texts.label("same_payment"), budget.amount, step=ctx.step_id, event=ev)
        if skipped:
            text = texts.t("assumptions.repeat_last", counterparty=cp.name, date=format_date(t.booked_at.date()))
            result.assumptions.append(Assumption(kind="other", text=text))
        return t, budget
    return None, None


async def _by_role(ctx: OpContext) -> str | None:
    from apps.agent.tools.payee_match import role_alias

    alias = role_alias(ctx.session.message or "")
    hits = [m.counterparty for m in await ctx.gw.search_counterparties(alias) if m.score >= 0.85] if alias else []
    if len(hits) != 1:
        return None
    ctx.labeler.register_counterparty(hits[0].name, hits[0].unp, hits[0].iban)
    return hits[0].id


def _said_purpose(ctx: OpContext, args: RepeatPaymentInput, name: str) -> str:
    """Назначение, которое назвал человек: ответом на вопрос, поправкой или в самой просьбе. Придуманное моделью — нет."""
    chosen = purposes.guard(str(ctx.session.resolved.get("purpose") or ""))
    if chosen or not args.purpose:
        return chosen
    from apps.agent.tools.ops.payment import _purpose_from_human

    said = ctx.labeler.unmask_text(str(args.purpose)).strip()
    human = [m for m in (ctx.session.human_messages or [ctx.session.message or ""]) if m and m.strip()]
    return purposes.guard(said) if not human or _purpose_from_human(said, human, name) else ""


async def _named_amount(ctx: OpContext, raw: str | None) -> str | None:
    """«повтори платёж бухгалтеру, но 90»: модель (или правила) сумму не передала, а человек её назвал — берём его сумму, а не
    сумму образца. Только если она одна, стоит словами «но / на / только N» и в реплике не больше одного получателя."""
    from apps.agent.core import intent, payees

    text = ctx.session.message or ""
    kept = _said_amount(ctx, raw)
    if kept or ctx.session.resolved.get("amount") or re.search(r"(?<![а-я])(?:если|кали|когда|больше|меньше)(?![а-я])", spoken(text)):
        return kept
    clean, _ = intent.normalize_money(text, about_money=True)
    said = {a for a in intent.user_amounts(clean) if a > 0}
    if len(said) != 1 or not OTHER_SUM_RE.search(spoken(clean)):
        return None
    try:
        book = await ctx.gw.directory()
    except BankError:
        return None
    if len({c.id for m in payees.mentions(text, book) for c in m.cps}) > 1:
        return None
    return f"{said.pop():.2f}"


def _said_amount(ctx: OpContext, raw: str | None) -> str | None:
    """Сумма из вызова модели — только если человек её назвал: «как в прошлый раз, но бухгалтеру» суммы не содержит, и берётся
    сумма образца. Иначе в одном ответе стояли «сумма 125,00» и «взял за образец платёж: 250,00» (круг проверяющих 3, С5)."""
    if not raw or ctx.session.resolved.get("amount") or not (ctx.session.message or "").strip():
        return raw
    from apps.agent.core import intent

    said: set[Any] = set()
    for text in [ctx.session.message or "", *(ctx.session.human_messages or [])[-1:]]:
        clean, _ = intent.normalize_money(text, about_money=True)
        said |= {a for a in intent.user_amounts(clean) if a > 0}
    value = parse_amount(str(raw))
    return raw if value is None or value in said else None


def _strange(cond: str, cp: Any, purpose: str) -> list[str]:
    """Слова условия, которые в платёж не попали: не получатель, не роль, не назначение и не сумма."""
    from apps.agent.tools.payee_match import role_alias

    known = [cp.name, getattr(cp, "short_name", "") or "", *(getattr(cp, "aliases", None) or []), purpose]
    return [w for w in conditions.left(cond, *known) if not role_alias(w)]


def again(sample: str, history: list[Transaction], today: date | None = None) -> tuple[str, str]:
    """Назначение нового платежа по образцу: (назначение, какое допущение назвать). Ежемесячный — следующий период; если до него
    далеко («за январь 2027» первого декабря) — без месяца: его человек не называл."""
    sample = sample.strip()
    if repeats.period_of(sample) and not INVOICE_RE.search(sample):
        shape = repeats.purpose_shape(sample)
        same = [t for t in history if repeats.purpose_shape(t.purpose or "") == shape]
        last = max(same, key=lambda t: t.booked_at).purpose if same else sample
        new = repeats.next_period(last.strip())[:210]
        if today is not None and repeats.too_early(new, today):
            return (again_purpose(repeats.without_period(last)) or new)[:210], "purpose_periodic_plain"
        return new, "purpose_periodic"
    text = again_purpose(sample)[:210]
    return text, "purpose_again" if text != sample else ""


async def repeat_payment(ctx: OpContext, args: RepeatPaymentInput) -> OpResult:
    if args.action == "list":
        return await list_templates(ctx)
    result = OpResult()
    step = ctx.step_id
    sample_amount = None
    sample_purpose = ""
    sample_date: date | None = None
    cp_raw = args.counterparty_id
    from_history = not args.document_number and not args.template_id
    the_last = args.last and from_history and not cp_raw and not ctx.session.resolved.get("counterparty_id")
    acc: Account | OpResult | None = None
    budget: Transaction | None = None
    if the_last:
        acc = await pick_account(ctx, args.from_account_id, Currency.BYN, NAME, result)
        if isinstance(acc, OpResult):
            return acc
        found, budget = await _last_payment(ctx, acc, result)
        cp_raw = found.counterparty_id if found is not None else None
    if args.document_number:
        docs, _ = await ctx.gw.tracked("list_documents", limit=100)
        sample = by_number([d for d in docs if d.type == "payment_order"], args.document_number)
        if sample is None or sample.payee is None:
            return bank_error_result(BankError("NOT_FOUND", details={"entity": "document"}))
        cp_raw, sample_amount = sample.payee.id, sample.amount
        sample_purpose = (sample.fields.purpose if sample.fields else "") or ""
        sample_date = sample.created_at.date()
    elif args.template_id:
        templates, ev_t = await ctx.gw.tracked("list_templates")
        tpl = next((t for t in templates if t.id == args.template_id), None)
        if tpl is None:
            return bank_error_result(BankError("NOT_FOUND", details={"entity": "template"}))
        cp_raw, sample_amount, sample_purpose = tpl.counterparty_id, tpl.amount, tpl.purpose
        ctx.facts.text(texts.label("payee"), tpl.title, step=step, event=ev_t)
    if not cp_raw and args.category and not ctx.session.resolved.get("counterparty_id"):
        found = await payee_by_category(ctx, args.category, args.period, NAME)
        if isinstance(found, OpResult):
            return found
        cp_raw = found.counterparty_id if found is not None else None
    if not cp_raw and from_history and not ctx.session.resolved.get("counterparty_id"):
        cp_raw = await _by_role(ctx)  # «как в прошлый раз, но бухгалтеру»: получатель назван ролью
    cp = await resolve_counterparty(ctx, cp_raw, NAME)
    if isinstance(cp, OpResult):
        return cp
    if acc is None:
        acc = await pick_account(ctx, args.from_account_id, Currency.BYN, NAME, result)
    if isinstance(acc, OpResult):
        return acc
    if args.document_number and sample_date is not None:
        # образец — названный документ (например, отклонённый): сумма и назначение из него, счёт — нынешний
        result.summary_lines.append(wt("steps.repeat_from", date=format_date(sample_date),
                                       amount=money(sample_amount), purpose=sample_purpose))  # fmt: skip
    elif not args.template_id:
        default_from = ctx.today - timedelta(days=120)
        period = period_of(ctx, args.period, None, None) if args.period else None
        a, b = (period.date_from, period.date_to) if period else (default_from, ctx.today)
        if period:
            period_assumption(result, period)
        rows, ev = await ctx.gw.tracked("list_transactions", acc.id, a, b, counterparty_id=cp.id,
                                        direction="debit", limit=200)  # fmt: skip
        rows = [t for t in rows if t.category != "bank_fee"]
        if not rows:
            place = texts.t("search_places.statement", date_from=format_date(a), date_to=format_date(b))
            return bank_error_result(BankError("NOT_FOUND", details={"entity": "transaction"}),
                                     query=cp.name, place=place)  # fmt: skip
        last = max(rows, key=lambda t: t.booked_at)
        sample_amount, sample_purpose, sample_date = last.amount, last.purpose, last.booked_at.date()
        f_from = ctx.facts.date(texts.t_or("fact_labels.template_from", "Образец — платёж от"), sample_date,
                                step=step, event=ev)  # fmt: skip
        result.fact_ids.append(f_from.id)
        result.summary_lines.append(wt("steps.repeat_from", date=format_date(sample_date),
                                       amount=money(sample_amount), purpose=sample_purpose))  # fmt: skip
    cond = "" if ctx.session.resolved.get("repeat_plain") else conditions.tail((ctx.session.message or "").split("\n")[0])
    shifted = conditions.shift(cond, sample_amount) if sample_amount is not None and conditions.relative(cond) else None
    if shifted is not None and not ctx.session.resolved.get("amount"):
        amount: Any = shifted  # «но на 20 больше»: сумма — от суммы образца, что бы ни передала модель
    else:
        amount = amount_of(ctx, await _named_amount(ctx, args.amount), operation=NAME)
    if isinstance(amount, OpResult):
        return amount
    if amount is not None and sample_amount is not None and amount != sample_amount:
        result.summary_lines.append(wt("steps.repeat_other_sum", amount=money(amount), was=money(sample_amount)))
    amount = amount or sample_amount
    if amount is None:
        return clarify_amount(ctx, cp, NAME)
    data = await repeats.read(ctx, acc.id, cp.id)
    if said := _said_purpose(ctx, args, cp.name):
        sample_purpose = said
    elif from_history:
        sample_purpose, why = again(sample_purpose, data[0] if data is not None else [], ctx.today)
        if why and sample_purpose:
            text = texts.t(f"assumptions.{why}", purpose=sample_purpose)
            result.assumptions.append(Assumption(kind="other", text=text))
    elif amount != sample_amount:
        sample_purpose = without_vat_sum(sample_purpose) or sample_purpose  # НДС прошлой суммы к новой не подходит
    if not sample_purpose:
        return clarify_purpose(NAME)
    if cond and (_strange(cond, cp, sample_purpose) or (conditions.relative(cond) and shifted is None)):
        # условие, которого код не понял: платёж «как в прошлый раз» вместо просьбы молча не готовится
        option = Option(id="o1", label=wt("clarify.repeat_condition.as_before", amount=money(sample_amount or amount)), payload={"repeat_plain": "yes"})
        other = Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})
        return clarify("other", "repeat_condition", [option, other], NAME, words=cond, amount=money(sample_amount or amount), counterparty=cp.name)
    draft = PaymentDraftInput(
        from_account_id=acc.id,
        counterparty_id=cp.id,
        amount=amount,
        currency=Currency.BYN,
        purpose=sample_purpose[:210],
    )
    checked = await precheck_or_error(ctx, draft, acc, cp, result)
    if isinstance(checked, OpResult):
        return checked
    pre, _ = checked
    dup, line = _duplicate(ctx, data, cp.id, amount, sample_purpose)
    result.checks.append(dup)
    if line:
        result.summary_lines.insert(0, line)  # «в этом месяце платёж уже был»: сразу в ответе, а не только в карточке
    try:
        doc = await create_payment_once(ctx, NAME, draft)
    except BankError as err:
        if err.code is not BankErrorCode.DUPLICATE_SUSPECTED:
            return bank_error_result(err, counterparty=cp.name)
        found = await repeats.same_or_error(ctx, err, result, cp_id=cp.id, counterparty=cp.name, account_id=acc.id,
                                            amount=amount, purpose=sample_purpose)  # fmt: skip
        if isinstance(found, OpResult):
            return found
        doc = found
    after_balance(ctx, pre, result, doc)
    later = {} if budget is None else {"last_date": format_date(budget.booked_at.date()),
                                       "last_amount": money(budget.amount)}  # fmt: skip
    brief = texts.t("operations.repeat_payment." + ("brief_budget" if later else "brief"), doc_number=doc.number,
                    date=format_date(sample_date) if sample_date else "—", amount=money(amount),
                    counterparty=cp.name, **later)  # fmt: skip
    return document_result(ctx, result, doc, brief)


def _duplicate(ctx: OpContext, data: Any, cp_id: str, amount: Any, purpose: str) -> tuple[Check, str]:
    if data is None:
        text = texts.t(f"checks.{repeats.CODE}.not_checked")
        return Check(code=repeats.CODE, result="not_checked", text=text, source="policy"), ""
    past = repeats.look(*data, cp_id=cp_id, amount=amount, today=ctx.today, purpose=purpose,
                        days=int(ctx.settings.policy_duplicate_days), exclude=repeats.skipped(ctx))  # fmt: skip
    return repeats.check_of(ctx, past, amount), repeats.short(past, amount)


OPERATION = Operation(
    name="repeat_payment",
    catalog_no=13,
    risk=RiskClass.DRAFT,
    input_model=RepeatPaymentInput,
    handler=repeat_payment,
    description_for_model=(
        "Повторить прошлый платёж получателю (или платёж по шаблону): та же сумма и назначение, новый черновик. "
        "Деньги не уходят — подписывает человек. Вызывай на «повтори аренду как в октябре», «как в прошлый раз»."
    ),
    section="payments",
    wave=2,
    example="Повтори аренду как в октябре",
    intent=(
        r"повтори|паутары|как в прошл\w*\s+(раз|месяц)|як у |как обычно|по шаблону|шаблон"
        r"|платеж\w*\s+заново|заново\s+платеж|такой\s+же\s+платеж"
    ),
)

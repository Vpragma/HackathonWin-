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

import re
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
    variants_of,
)
from apps.common.agent_response import Option, ResponseView
from apps.common.bank import EDITABLE_STATUSES, BankError, BankErrorCode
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
    document_id: str | None = Field(default=None, max_length=32, description="Повторить этот документ: реквизиты из него")
    favorite: bool = Field(default=False, description="Образец — избранный документ (шаблон) этого контрагента")
    allow_duplicate: bool = Field(default=False, description="Человек подтвердил: нужен второй такой же документ")


STATUS_WORDS = {"draft": "черновик", "awaiting_signature": "ждёт подписи"}

# --- назначение — только суть (запись 02.12 11:45, п. 2) -------------------------------------------------------------
_W = r"(?<![а-яё])"
SERVICE_RES = [
    # «…, получателя уточню», «сумму скажу следующим сообщением», «счёт укажу отдельно», «остальные детали дам дальше»
    re.compile(r"[,;.]?\s*" + _W + r"(?:получател\w*|сумм\w*|сч[её]т\w*(?:\s+получател\w*)?|реквизит\w*|назначени\w*|детал\w*|остальн\w*(?:\s+детал\w*)?|номер\w*\s+договор\w*)\s+(?:\S+\s+){0,2}?(?:уточн\w*|скаж\w*|назов\w*|пришл\w*|дам|сообщ\w*|укаж\w*|подбира\w*|позже|потом|отдельн\w*|следующ\w*|дальше|пока\s+не\s+\w+)\b.*$", re.I),
    re.compile(r"[,;.]?\s*" + _W + r"(?:втор\w+|лишн\w+)\s+(?:документ\w*|плат[её]ж\w*|черновик\w*)\s+не\s+нуж\w*.*$", re.I),
    re.compile(r"[,;.]?\s*" + _W + r"(?:остальное|прочее)\s+(?:как\s+сказал\w*|не\s+меняй\w*|оставь\w*).*$", re.I),
    re.compile(r"[,;.]?\s*" + _W + r"(?:этого|этот|в\s+этом)\s+черновик\w*.*$", re.I),
]
LEAD_RE = re.compile(r"^(?:(?:нет|стоп|ладно|короче|ну|хорошо|ок|окей|итак)[\s,.!:—-]+)+", re.I)
MONTH_FORMS = [
    ("январь", "января", "январе"), ("февраль", "февраля", "феврале"), ("март", "марта", "марте"), ("апрель", "апреля", "апреле"),
    ("май", "мая", "мае"), ("июнь", "июня", "июне"), ("июль", "июля", "июле"), ("август", "августа", "августе"),
    ("сентябрь", "сентября", "сентябре"), ("октябрь", "октября", "октябре"), ("ноябрь", "ноября", "ноябре"), ("декабрь", "декабря", "декабре"),
]  # fmt: skip
MONTH_ANY_RE = re.compile(_W + r"(" + "|".join(f for forms in MONTH_FORMS for f in forms) + r")(?![а-яё])", re.I)
SWAP_RE = re.compile(_W + r"(?:поменя\w*|замени\w*|измени\w*|исправ\w*|смени\w*|вместо)" + r"(?![а-яё])", re.I)


def purpose_core(text: str | None) -> str | None:
    """Назначение без служебных слов и обрывков просьбы: «за расходники, получателя уточню» → «за расходники»."""
    if not text:
        return text
    out = LEAD_RE.sub("", text.strip())
    for rx in SERVICE_RES:
        out = rx.sub("", out)
    out = out.strip(" ,;.—-")
    return out or None


def month_of(word: str) -> tuple[int, int] | None:
    low = word.lower()
    for i, forms in enumerate(MONTH_FORMS):
        if low in forms:
            return i, forms.index(low)
    return None


def swap_month(purpose: str | None, message: str) -> str | None:
    """«Повтори аренду, только поменяй месяц на декабрь»: в назначении меняется только месяц, остальное — как было (С4)."""
    if not purpose or not SWAP_RE.search(message):
        return purpose
    said = [m for m in (month_of(w) for w in MONTH_ANY_RE.findall(message)) if m is not None]
    if not said:
        return purpose
    target = said[-1][0]

    def put(m: re.Match[str]) -> str:
        found = month_of(m.group(1))
        if found is None:
            return m.group(1)
        word = MONTH_FORMS[target][found[1]]
        return word.capitalize() if m.group(1)[:1].isupper() else word

    return MONTH_ANY_RE.sub(put, purpose)


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().replace("ё", "е").split()).strip(" .,«»\"")


async def same_waiting(ctx: OpContext, payee_id: str, payee_iban: str, amount: Decimal | None, purpose: str | None) -> Any | None:
    """Дублей нет (запись человека 02.12 11:45, п. 2): черновик или документ на подписи тому же получателю на ту же
    сумму (и с тем же назначением, если оно названо) уже есть — его и показать. Назначение другое — это другой платёж."""
    if amount is None:
        return None
    try:
        docs, _ = await ctx.gw.tracked("list_documents", limit=500)
    except BankError:
        return None
    head = payee_id.split("~", 1)[0]
    for d in docs:
        if d.status not in EDITABLE_STATUSES or d.payee is None or d.amount is None or d.amount != amount:
            continue
        if d.payee.id.split("~", 1)[0] != head and not (payee_iban and d.payee.iban == payee_iban):
            continue
        theirs = d.fields.purpose if d.fields is not None else ""
        if purpose and theirs and _norm(purpose) != _norm(theirs):
            continue
        return d
    return None


def _variant_label(v: dict[str, Any]) -> str:
    if v["source"] == "directory":
        return T("ask.payee_account.option_directory", acc=payee_tail(v["iban"]))
    paid = format_date(v["last_paid"]) if v.get("last_paid") else ""
    number = (v["document_ids"] or [""])[0]
    return T("ask.payee_account.option_document", acc=payee_tail(v["iban"]), number=number, date=paid)


def _source(found: list[Purse], chosen: str | None, usual: str | None, repeat: bool, amount: Decimal | None) -> Purse | None:
    """Счёт списания: выбранный человеком; у повтора — счёт прошлого платежа; у нового платежа — свой счёт с известным
    остатком, на котором хватает денег (не хватает ни на одном — привычный, иначе самый полный)."""
    by_id = {p.acc.id: p for p in found}
    if chosen and chosen in by_id:
        return by_id[chosen]
    if repeat and usual in by_id:
        return by_id[usual]
    own = [p for p in found if p.listed]
    known = [p for p in own if p.balance is not None]
    if amount is not None:
        enough = [p for p in known if p.balance is not None and p.balance >= amount]
        if enough:
            return next((p for p in enough if p.acc.id == usual), enough[0])
    habit = by_id.get(usual or "")
    if habit is not None and habit.listed and habit.balance is not None:
        return habit
    return (sorted(known, key=lambda p: p.balance or 0, reverse=True) or own or found or [None])[0]


async def tz_payment(ctx: OpContext, args: PaymentInput) -> OpResult:
    mine = args.model_dump(exclude_none=True)
    step = ctx.step_id
    result = OpResult()
    notes: list[str] = []

    await ctx.begin_phase("tz_payee")
    sample = None  # документ-образец: назван номером или взят из избранного
    if args.document_id:
        try:
            sample, _ = await ctx.gw.tracked("get_document", args.document_id.lstrip("№ ").strip())
        except BankError as err:
            if err.code is not BankErrorCode.NOT_FOUND:
                raise
        if sample is None or sample.payee is None or sample.amount is None:
            line = T("pay.no_document", number=args.document_id)
            await ctx.end_phase(line, "error")
            return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    cp = await resolve_payee(ctx, NAME, sample.payee.id if sample is not None else args.counterparty_id, args.query, mine)
    if isinstance(cp, OpResult):
        await ctx.end_phase(cp.brief or T("phase.payee_asked"), "clarification" if cp.clarification else "ok")
        return cp
    if sample is None and args.favorite:
        docs, _ = await ctx.gw.tracked("list_documents", limit=500)
        head = cp.id.split("~", 1)[0]
        marked = [d for d in docs if d.details.get("favorite") and d.payee is not None and d.amount is not None
                  and d.payee.id.split("~", 1)[0] == head]  # fmt: skip
        if not marked:
            line = T("pay.no_favorite", counterparty=cp.name)
            await ctx.end_phase(line)
            options = [call_option(1, T("ask.no_favorite.last"), NAME, counterparty_id=cp.id, repeat=True),
                       Option(id="cancel", label=T("ask.other_account.cancel"), payload={"action": "cancel"})]  # fmt: skip
            return choose(NAME, "no_favorite", options, counterparty=cp.name)
        sample = marked[0]
        cp, _ = await ctx.gw.tracked("get_counterparty", sample.payee.id)
    variants = await variants_of(ctx, cp)
    chosen = next((v for v in variants if v["counterparty_id"] == cp.id), None)
    await ctx.end_phase(T("phase.payee_accounts", counterparty=cp.name, count=str(len(variants))))

    await ctx.begin_phase("tz_sample")
    rows = await payments_to(ctx, cp, HISTORY_FROM, ctx.today)
    last = rows[0][0] if rows else None
    if sample is not None:
        # образец — названный документ: сумма, назначение и счёт списания из него
        last = next((t for t, _ in rows if t.document_id == sample.id), None) or last
        if last is not None and last.document_id != sample.id and sample.fields is not None:
            last = last.model_copy(update={"amount": sample.amount, "purpose": sample.fields.purpose,
                                           "account_id": sample.fields.from_account_id, "document_id": sample.id,
                                           "booked_at": sample.created_at})  # fmt: skip
    if args.repeat and last is None:
        line = T("pay.nothing_to_repeat", counterparty=cp.name)
        await ctx.end_phase(line)
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    # сумма и назначение: из просьбы или из ответа человека на вопрос (его записывает код разговора в `resolved`)
    named = args.amount or str(ctx.session.resolved.get("amount") or "")
    said = parse_amount(named) if named else None
    amount: Decimal | None = said if said is not None else (last.amount if args.repeat and last is not None else None)
    purpose = purpose_core(args.purpose) or (last.purpose if args.repeat and last is not None else None)
    if args.repeat and last is not None and not args.purpose:
        purpose = swap_month(purpose, ctx.session.message)  # «только поменяй месяц на декабрь»
    if args.repeat and last is not None:
        notes.append(T("pay.sample", number=last.document_id or "", date=format_date(last.booked_at.date()),
                       amount=format_money(last.amount, last.currency)))  # fmt: skip
        await ctx.end_phase(notes[0])
    else:
        await ctx.end_phase(T("phase.new_payment"))

    # сначала деньги: если на счёте не хватает, спрашивать про счёт получателя незачем
    await ctx.begin_phase("tz_account")
    found = await purses(ctx)
    named_account = args.from_account_id or str(ctx.session.resolved.get("tz_account") or "") or None
    purse = _source(found, named_account, last.account_id if last is not None else None, args.repeat, amount)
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
            call_option(i, _variant_label(v), NAME, **{**mine, "counterparty_id": v["counterparty_id"], "query": None})
            for i, v in enumerate(variants, start=1)
        ]  # fmt: skip
        asked = choose(NAME, "payee_account", options, counterparty=cp.name,
                       accounts=", ".join(payee_tail(v["iban"]) for v in variants))  # fmt: skip
        asked.assumptions = result.assumptions
        return asked
    chosen = chosen or variants[0]
    number = (chosen["document_ids"] or [""])[0]
    if chosen["source"] == "invoice":
        notes.append(T("pay.from_invoice", counterparty=cp.name))  # получатель из приложенного счёта
    elif not chosen["in_directory"]:
        # контрагента нет в справочнике банка: реквизиты — из прошлого платежа, и человек об этом знает
        notes.append(T("pay.from_history", counterparty=cp.name, number=number))
        assume(result, "requisites_from_document", counterparty=cp.name, number=number)
    elif chosen["source"] == "document":
        notes.append(T("pay.account_from_history", acc=payee_tail(chosen["iban"]), number=number))
    else:
        notes.append(T("pay.account_from_directory", acc=payee_tail(chosen["iban"])))
    gap(result, "no_fees")

    if not args.allow_duplicate and (twin := await same_waiting(ctx, chosen["counterparty_id"], chosen["iban"], amount, purpose)) is not None:
        # такой документ уже ждёт: показать его, новый не создавать; второй — только по явному «создать ещё один»
        status = STATUS_WORDS.get(str(getattr(twin.status, "value", twin.status)), "ждёт подписи")
        line = T("pay.duplicate", number=twin.number, amount=format_money(twin.amount or 0, twin.currency),
                 counterparty=twin.payee.name if twin.payee else cp.name,
                 purpose=(twin.fields.purpose if twin.fields else "") or "—", status=status)  # fmt: skip
        await ctx.end_phase(line)
        options = [call_option(1, T("ask.duplicate.again"), NAME, **{**mine, "counterparty_id": chosen["counterparty_id"], "query": None,
                                                                   "allow_duplicate": True, "amount": f"{amount:.2f}" if amount is not None else None}),
                   Option(id="cancel", label=T("ask.duplicate.keep"), payload={"action": "cancel"})]  # fmt: skip
        asked = choose(NAME, "duplicate", options)
        asked.clarification.question = " ".join([line, asked.clarification.question])  # type: ignore[union-attr]
        asked.view = ResponseView(link_url=f"/tz/documents/{twin.id}")
        ctx.session.resolved["duplicate_of"] = twin.id
        return asked

    # дальше — общая операция платежа: проверки, документ в банке, карточка подписи
    ctx.session.resolved["counterparty_id"] = chosen["counterparty_id"]
    ctx.session.resolved["from_account_id"] = purse.acc.id
    if args.repeat and last is not None:
        # повтор: сумма и назначение — из прошлого платежа в банке, а не из слов просьбы («повтори последний…»)
        if not args.purpose:
            ctx.session.resolved["purpose_exact"] = (purpose or last.purpose or "")[:210]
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
    if made.clarification is not None and made.clarification.operation == "create_payment_draft":
        # вопрос общей операции («сколько и за что?») остаётся за этой: ответ человека вернётся сюда же, со счётом
        # получателя и счётом списания, которые уже выбраны
        made.clarification.operation = NAME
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
    # признак намерения узкий; в других банках операция из отбора «о чём просит человек» исключена
    # (apps/agent/core/bank_caps.py, BANK_ONLY) — там работают общие операции платежа
    intent=r"повтор\w*\s+(?:\S+\s+)?плат[её]ж|по\s+шаблону",
)

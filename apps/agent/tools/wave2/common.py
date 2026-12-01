"""Общее для операций второй волны: тексты, получатель, счёт, период, создание документа с ключом идемпотентности.

Правила те же, что у операций первой волны (`tools/ops`): получателя и сумму не угадываем (Р-09), деньги считает
банк или код в Decimal (Р-40), черновик создаётся один раз на ход (ключ идемпотентности строит код).
Модуля подтверждения и `SigningGateway` здесь нет.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.cost import fee_of
from apps.agent.tools.payee_ref import payee_by_id
from apps.agent.tools.periods import Period, all_time, is_all_time, resolve_period
from apps.agent.tools.said_name import said_name
from apps.common.agent_response import Assumption, Check, Fact, Option
from apps.common.bank import (
    Account,
    Balance,
    BankError,
    BankErrorCode,
    Counterparty,
    CounterpartyMatch,
    Document,
    DocumentDraftInput,
    PaymentDraftInput,
)
from apps.common.money import Currency, format_amount, format_date, format_money, parse_amount, q

DRAFT_TEXTS = Path(__file__).with_name("texts_draft.json")
D = Decimal
Z = Decimal("0.00")


# --- тексты ---------------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _draft() -> dict[str, Any]:
    return json.loads(DRAFT_TEXTS.read_text(encoding="utf-8"))


def _draft_node(key: str) -> Any:
    node: Any = _draft()
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise texts.TextError(key)
        node = node[part]
    return node


def wt(key: str, **values: Any) -> str:
    """Текст по ключу: сначала texts/agent.ru.json (редактор), иначе черновик из texts_draft.json."""
    if texts.has(key):
        return texts.t(key, **values)
    node = _draft_node(key)
    if not isinstance(node, str):
        raise texts.TextError(f"{key} — не строка")
    return texts.fill(node, **values)


def wlist(key: str) -> list[str]:
    """Список строк по ключу (заголовки колонок и т. п.): texts/ или черновик."""
    node = texts.node(key) if texts.has(key) else _draft_node(key)
    if not isinstance(node, list):
        raise texts.TextError(f"{key} — не список")
    return [str(x) for x in node]


def wlabel(key: str, **values: Any) -> str:
    return wt(f"fact_labels.{key}", **values)


def category_name(code: str) -> str:
    """Название категории выписки; незнакомая банку-адаптеру категория — «прочее»."""
    try:
        return wt(f"categories.{code}")
    except texts.TextError:
        return wt("categories.other")


def money(amount: Decimal, currency: Currency | str = Currency.BYN) -> str:
    return format_money(amount, currency)


def check(code: str, result: str, fact_ids: list[str] | None = None, **values: Any) -> Check:
    text = texts.t_or(f"checks.{code}.{result}", texts.t_or(f"checks.{code}.title", code), **values)
    base = result if result == "not_checked" else result.split("_")[0]  # «passed_own» — другой текст, итог тот же
    return Check(code=code, result=base, text=text, fact_ids=fact_ids or [], source="policy")  # type: ignore[arg-type]


def error(err: BankError, **values: Any) -> OpResult:
    return OpResult(status="error", error=explain_bank_error(err, values=values))


# Где искали — для пункта «почему» в разборе ошибки «не нашёл» (texts: search_places.*)
SEARCH_PLACES = {
    "counterparty": "counterparties",
    "invoice": "invoices",
    "document": "documents",
    "obligation": "calendar",
}


def search_place(entity: str) -> str:
    return texts.t_or(f"search_places.{SEARCH_PLACES.get(entity, '')}", texts.t("search_places.bank"))


def not_found(entity: str, query: str = "") -> OpResult:
    return error(
        BankError(BankErrorCode.NOT_FOUND, details={"entity": entity}), query=query, place=search_place(entity)
    )


def bad_input(field: str, reason: str = "format") -> OpResult:
    return error(BankError(BankErrorCode.INVALID_REQUISITES, field=field, details={"reason": reason}))


def clarify(topic: str, key: str, options: list[Option], operation: str, **values: Any) -> OpResult:
    question = wt(f"clarify.{key}.question", **values)
    return OpResult(
        status="clarification",
        brief=question,
        clarification=Clarification(
            topic=topic, question=question, reason=wt(f"clarify.{key}.why", **values), options=options,
            operation=operation,
        ),
    )  # fmt: skip


def ask_date_again(ctx: OpContext, operation: str, field: str, said: str, day: date | None) -> OpResult:
    """Дата названа, но не годится: прошла или такой нет. Говорим почему и спрашиваем снова — молча переспросить значит
    ничего не объяснить."""
    label, said = texts.label(f"{operation}__{field}"), ctx.labeler.unmask_text(said).strip()[:40]
    if day is not None:
        ctx.facts.date(label, day, step=ctx.step_id, event=None, source="user")
        why = texts.t("clarify.date_again.past", date=format_date(day))
    else:
        ctx.facts.text(label, said, step=ctx.step_id, event=None, source="user")
        why = texts.t("clarify.date_again.unknown", said=said)
    question = f"{why} {wt(f'clarify.{operation}__{field}.question')}"
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="other", question=question, reason=texts.t("clarify.date_again.why"), options=[],
        operation=operation))  # fmt: skip


# --- период ---------------------------------------------------------------------------------------------------
def period_of(ctx: OpContext, phrase: str | None, date_from: date | None, date_to: date | None,
              default_days: int = 30) -> Period:  # fmt: skip
    if is_all_time(phrase) or is_all_time(ctx.session.message):
        return all_time(ctx.today)
    if date_from or date_to:
        a = date_from or date_to
        b = date_to or date_from
        assert a is not None and b is not None
        a, b = min(a, b), max(a, b)
        return Period(a, b, phrase or f"{format_date(a)}–{format_date(b)}", True)
    period = resolve_period(phrase, ctx.today, default_days=default_days)
    if not period.explicit and phrase and phrase.strip():
        # Модель передаёт месяц без предлога («октябрь»): пробуем «за октябрь», чтобы не терять период.
        retry = resolve_period(f"за {phrase.strip()}", ctx.today, default_days=default_days)
        if retry.explicit:
            return Period(retry.date_from, retry.date_to, phrase.strip(), True)
    return period


def period_assumption(result: OpResult, period: Period) -> None:
    if period.phrase == f"{format_date(period.date_from)}–{format_date(period.date_to)}":
        return  # период взят из прошлого ответа числами: «понял 01.11–25.11 как 01.11–25.11» ни о чём не говорит
    result.assumptions.append(Assumption(kind="period", text=texts.t(
        "assumptions.period", phrase=period.phrase, date_from=format_date(period.date_from),
        date_to=format_date(period.date_to))))  # fmt: skip


def clarify_unsure(ctx: OpContext, found: Any, operation: str) -> OpResult:
    """Сумма названа не до конца («300 рублей с копейками») или двояко («сотку с полтиной»): один вопрос."""
    for value in found.choices:
        ctx.facts.money(texts.label("amount"), value, step=ctx.step_id, event=None, source="user")
    options = [Option(id=f"o{i}", label=money(v), payload={"amount": f"{v:.2f}"})
               for i, v in enumerate(found.choices, start=1)]  # fmt: skip
    odd = found.unsure == "odd"  # «1e9 рублей»
    # «1e9» и «0x64» в ответе не повторяем: число в таком виде человеку не показывается
    plain = odd and re.search(r"\d[a-zа-я]", found.text, re.IGNORECASE) is not None
    if odd and not plain:
        ctx.facts.text(texts.label("amount"), found.text, step=ctx.step_id, event=None, source="user")
    kind = "odd_plain" if plain else "odd" if odd else "poltina" if found.choices else "kopecks"
    amount = ""
    if found.unsure == "letter":  # «1О0»: буква вместо цифры — называем, каким числом это похоже
        kind, amount = "letter", money(found.choices[0])
        ctx.facts.text(texts.label("amount"), found.text, step=ctx.step_id, event=None, source="user")
    key = f"clarify.amount.question_{kind}"
    question = texts.t(key, words=found.text.strip(), amount=amount)
    if options:
        options.append(Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"}))
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="amount", question=question, reason=texts.t("clarify.amount.why"), options=options,
        operation=operation))  # fmt: skip


# операции, у которых граница — сама суть просьбы: правило, лимит карты, лимит овердрафта, «оставь не меньше 2 000»
BOUND_OPS = ("set_assistant_rule", "manage_card", "change_overdraft", "create_payment_batch")


def _bound(found: Any, operation: str) -> bool:
    """«Лимит не больше 300», «никогда не плати больше 500»: число понято до конца, спрашивать о нём нечего."""
    from apps.agent.core import intent

    return operation in BOUND_OPS and found.unsure == "odd" and intent.is_bound(found.text)


def amount_of(ctx: OpContext, raw: str | None, *, allow_zero: bool = False,
              resolved_key: str | None = "amount", operation: str = "") -> Decimal | None | OpResult:  # fmt: skip
    """Сумма из слов человека. Нет — None (вопрос задаст операция). Не сумма или не больше нуля — ошибка."""
    value = (ctx.session.resolved.get(resolved_key) if resolved_key else None) or raw
    unsure = ctx.session.unsure_amount
    chosen = bool(resolved_key and ctx.session.resolved.get(resolved_key))
    if unsure is not None and not chosen and not _bound(unsure, operation):
        return clarify_unsure(ctx, unsure, operation)  # «с копейками» — сколько, не сказано
    if value in (None, ""):
        return None
    amount = parse_amount(str(value))
    if amount is None:
        # модель передала сумму словами («1500 рублей»): берём единственную сумму из слов человека
        from apps.agent.core import intent

        clean, _ = intent.normalize_money(str(value), about_money=True)
        got = [a for a in intent.user_amounts(clean) if a > 0]
        said = [a for a in intent.user_amounts(ctx.session.message or "") if a > 0]
        amount = got[0] if len(got) == 1 else said[0] if len(said) == 1 else None
    if amount is None or amount < 0 or (amount == 0 and not allow_zero):
        return bad_input("amount")
    return q(_kept_amount(ctx, amount))


def _kept_amount(ctx: OpContext, amount: Decimal) -> Decimal:
    """«100 евро, ой нет, лучше 120»: в вызове взятая назад сумма — верна та, что сказана последней (деньги!)."""
    from apps.agent.core import intent, takeback

    said = ctx.session.message or ""
    every = {q(a) for a in intent.user_amounts(intent.normalize_money(said, about_money=True)[0]) if a > 0}
    kept = {q(a) for a in takeback.amounts(intent.normalize_money(said, about_money=True)[0]) if a > 0}
    return kept.pop() if len(kept) == 1 and len(every) > 1 and q(amount) in every - kept else amount


# --- получатель и счёт -----------------------------------------------------------------------------------------
async def _usual(ctx: OpContext, operation: str) -> list[Option]:
    """Варианты к вопросу «кому?»: кому уже выставляли счета, а для сверки — с кем рассчитываются чаще всего."""
    from apps.agent.tools.ops.counterparty import option_for

    if operation not in ("issue_invoice", "reconcile_counterparty"):
        return []
    try:
        book = {c.id: c for c in await ctx.gw.directory()}
        if operation == "issue_invoice":
            invoices = await ctx.gw.list_invoices("outgoing")
            recent = sorted(invoices, key=lambda i: i.issued_at, reverse=True)
            ids = list(dict.fromkeys(i.counterparty_id for i in recent))
        else:
            ids = [c.id for c in sorted(book.values(), key=lambda c: -(c.payments_count or 0)) if c.payments_count]
    except BankError:
        return []
    found = [book[i] for i in ids if i in book][:3]
    for cp in found:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    options = [option_for(cp, n) for n, cp in enumerate(found, start=1)]
    other = Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})
    return [*options, other] if options else []


def _lines(ctx: OpContext) -> list[str]:
    """Просьба и ответы человека на вопросы по ней, по строке на каждую."""
    return [line for line in (ctx.session.message or "").splitlines() if line.strip()] or [""]


def _named_last(ctx: OpContext) -> str:
    lines = _lines(ctx)
    return said_name(lines[-1]) or said_name(lines[0])


async def _named_instead(ctx: OpContext) -> str | None:
    """В просьбе — имя, которого в справочнике нет, а в ответе на «кому?» — то, которое есть: берём его."""
    from apps.agent.core import payees
    from apps.agent.tools.ops.counterparty import look_up

    first, *answers = _lines(ctx)
    name = said_name(first)
    if not answers or not name or payees.mentions(name, await ctx.gw.directory()):
        return None
    found = [m for m in await ctx.gw.search_counterparties(answers[-1]) if m.score >= 0.85]
    found = found or (await look_up(ctx.gw, answers[-1], answers[-1]))[0]
    return found[0].counterparty.id if len(found) == 1 else None


async def _unknown(ctx: OpContext, name: str, operation: str) -> OpResult | None:
    """Имя названо, а в справочнике его нет: так и сказать и спросить, кому, — вместо «получателя вы не назвали»."""
    key = f"clarify.counterparty.question_unknown_{operation}"
    if not name or not texts.has(key) or re.fullmatch(r"cp_\w+|[\d\s]+", name):
        return None
    from apps.agent.core import payees

    if payees.mentions(name, await ctx.gw.directory()):
        return None  # похожие в справочнике есть: «не нашёл» было бы неправдой
    ctx.labeler.register_counterparty(name)
    question = texts.t(key, name=name)
    # «Показать список» — как под ошибкой «не нашёл»: весь справочник по страницам (apps/agent/admin/error_buttons.py)
    every = Option(
        id="show_all", label=texts.t("clarify.counterparty.show_list"), payload={"action": "more", "offset": 0}
    )
    usual = await _usual(ctx, operation)
    other = usual[-1:] or [Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})]
    why = texts.t("clarify.counterparty.why_unknown", place=search_place("counterparty"))
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="counterparty", question=question, reason=why,
        options=[*usual[:-1], every, *other], operation=operation))  # fmt: skip


async def resolve_counterparty(ctx: OpContext, raw: str | None, operation: str) -> Counterparty | OpResult:
    """Получатель по id, метке или названию. Несколько похожих — вопрос с вариантами (Р-09), не угадываем."""
    last = None if ctx.session.nobody else ctx.session.last_counterparty_id
    if operation in ("issue_invoice", "reconcile_counterparty") and not ctx.session.resolved.get("counterparty_id"):
        raw = await _named_instead(ctx) or raw
    value = ctx.session.resolved.get("counterparty_id") or raw or last
    sure = bool(ctx.session.resolved.get("counterparty_id")) or (bool(value) and not raw)  # точно номер, а не имя
    if ctx.session.reference is not None and not ctx.session.resolved.get("counterparty_id"):
        value, sure = ctx.session.reference[0], True  # «выставь этим ребятам счёт»: получателя назвал человек ссылкой
    if not value and operation in ("issue_invoice", "reconcile_counterparty", "get_tariffs_and_limits"):
        from apps.agent.tools.ops.counterparty import named_in_message

        if await named_in_message(ctx) is None:
            if (unknown := await _unknown(ctx, _named_last(ctx), operation)) is not None:
                return unknown
            # «выставь счёт на 300», «сверь расчёты»: кому и с кем — не сказано, это вопрос, а не «ничего не нашёл»
            question = texts.t(f"clarify.counterparty.question_{operation}")
            return OpResult(status="clarification", brief=question, clarification=Clarification(
                topic="counterparty", question=question, reason=texts.t("clarify.counterparty.why_unsaid"),
                options=await _usual(ctx, operation), operation=operation))  # fmt: skip
    if not value and ctx.session.nobody:
        # вместо имени пришло служебное слово, а имя в реплике есть: «Нужно повторить платёж Ковалёву»
        from apps.agent.core import payees
        from apps.agent.tools.ops.counterparty import named_in_message

        named = await named_in_message(ctx)
        value = " ".join(payees.core(named)) if named is not None else None
    if not value and (operation in ("repeat_payment", "schedule_payment") or ctx.session.nobody):
        # «повтори, как в прошлый раз», а кому — не сказано: спросить, а не «ничего не нашёл» (круг 10)
        from apps.agent.tools.ops.counterparty import _ask_whom

        asked = await _ask_whom(ctx, OpResult())
        if asked.clarification is not None:
            asked.clarification.operation = operation
        return asked
    if not value:
        # «выставь счёт ростку»: модель или правила имени не передали, а человек его назвал
        from apps.agent.core import payees
        from apps.agent.tools.ops.counterparty import named_in_message

        named = await named_in_message(ctx)
        # словом, а не номером: у «Стройдрева» есть двойник — дальше помощник спросит, кого из них
        value = " ".join(payees.core(named)) if named is not None else None
    if not value:
        return not_found("counterparty")
    value = ctx.labeler.unmask_text(str(value)).strip()
    known = ctx.session.known.get(value)
    if known is not None:
        value, sure = known[0].id, True
    try:
        cp = await payee_by_id(ctx.gw, value, requisites=sure)
    except BankError as err:
        return error(err)
    if cp is None:
        matches = [m for m in await ctx.gw.search_counterparties(value) if m.score >= 0.85]
        if not matches or len(matches) > 1:
            # «Лакраска» от модели, «Савицкий» из двух: имя, названное в реплике, — в справочнике клиента
            from apps.agent.tools.ops.counterparty import look_up, named_in_message

            named = await named_in_message(ctx)
            if named is not None and (not matches or any(m.counterparty.id == named.id for m in matches)):
                from apps.agent.core import payees

                if not payees.twins(named, [m.counterparty for m in matches]):
                    matches = [m for m in matches if m.counterparty.id == named.id] or [
                        CounterpartyMatch(counterparty=named, score=0.95, matched_by="name")
                    ]
            if not matches:
                matches = (await look_up(ctx.gw, value, ctx.session.message or ""))[0]
        if not matches:
            # номер получателя, похожий на УНП или счёт: по реквизитам не нашёлся — спрашиваем банк по номеру
            try:
                cp = await payee_by_id(ctx.gw, value, requisites=True)
            except BankError as err:
                return error(err)
            if cp is None and operation in ("repeat_payment", "schedule_payment") and described(value):
                from apps.agent.tools.ops.counterparty import _ask_whom

                asked = await _ask_whom(ctx, OpResult())
                if asked.clarification is not None:
                    asked.clarification.operation = operation
                return asked
            if cp is None:
                unknown = await _unknown(ctx, _named_last(ctx) or value, operation)
                return unknown or not_found("counterparty", value)
        if len(matches) > 1:
            # «савицкому алексею» при Савицком Олеге и Савицком Алексее — имя в словах человека решает (haiku-3,
            # H-440); как у поиска получателя для платежа (apps/agent/tools/payee_match.py, refine)
            from apps.agent.tools.payee_match import refine

            narrowed = refine(matches, value, ctx.session.message or "")
            if len(narrowed) == 1:
                matches = narrowed
        if len(matches) > 1:
            options = []
            for i, m in enumerate(matches[:5], start=1):
                cp = m.counterparty
                options.append(Option(id=f"o{i}", label=texts.t("clarify.counterparty.option", counterparty=cp.name,
                                                                 unp=cp.unp or ""),
                                      payload={"counterparty_id": cp.id}))  # fmt: skip
            # «сверь расчёты с Савицким», «выставь счёт Савицкому» — не «кому платим?»
            other = operation in ("reconcile_counterparty", "issue_invoice", "get_tariffs_and_limits", "check_payee")
            question = texts.t("clarify.counterparty.question_who" if other else "clarify.counterparty.question")
            return OpResult(status="clarification", brief=question, clarification=Clarification(
                topic="counterparty", question=question,
                reason=texts.t("clarify.counterparty.why_read" if other else "clarify.counterparty.why"),
                options=options, operation=operation))  # fmt: skip
        if cp is None:
            try:
                cp = await ctx.gw.get_counterparty(matches[0].counterparty.id)
            except BankError as err:
                return error(err)
    ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    ctx.session.last_counterparty_id = cp.id
    return cp


def described(value: str) -> bool:
    """Не имя, а описание: «вывоз отходов», «уборка офиса» — два слова и больше, строчными, без цифр."""
    return value == value.lower() and len(value.split()) >= 2 and not re.search(r"\d", value)


async def pick_account(ctx: OpContext, wanted: str | None, currency: Currency | str, operation: str,
                       result: OpResult | None = None) -> Account | OpResult:  # fmt: skip
    """Счёт списания: названный — его; один подходящий в валюте — его, с допущением; несколько — вопрос."""
    accounts, _ = await ctx.gw.tracked("list_accounts")
    wanted = ctx.session.resolved.get("from_account_id") or wanted
    cur = currency.value if isinstance(currency, Currency) else str(currency)
    if wanted:
        for acc in accounts:
            if acc.id == wanted:
                return acc
        return not_found("account")
    candidates = [
        a for a in accounts if a.currency == cur and a.status == "active" and a.kind in ("current", "currency")
    ]
    if len(candidates) == 1:
        acc = candidates[0]
        if result is not None:
            result.assumptions.append(Assumption(kind="account", text=texts.t(
                "assumptions.account_single", account=acc.title, currency=cur)))  # fmt: skip
        ctx.labeler.label("iban", acc.iban)
        return acc
    if not candidates:
        return error(BankError(BankErrorCode.ACCOUNT_BLOCKED, details={"reason": "bank_block"}), account="")
    options = []
    for i, acc in enumerate(candidates, start=1):
        bal = acc.balance or await ctx.gw.get_balance(acc.id)
        options.append(Option(id=f"o{i}", label=texts.t("clarify.account.option", account=acc.title,
                                                         available=money(bal.available, bal.currency)),
                              payload={"from_account_id": acc.id}))  # fmt: skip
    question = texts.t("clarify.account.question")
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="account", question=question, reason=texts.t("clarify.account.why"), options=options,
        operation=operation))  # fmt: skip


# --- запись: черновик один раз --------------------------------------------------------------------------------
async def _once(ctx: OpContext, method: str, draft: Any, key: str) -> Document:
    """Запись с ключом идемпотентности. Банк не ответил — сначала выясняем, создан ли документ, потом один повтор."""
    try:
        return await getattr(ctx.gw, method)(draft, idempotency_key=key)
    except BankError as err:
        if err.code not in (BankErrorCode.STATUS_UNKNOWN, BankErrorCode.BANK_UNAVAILABLE):
            raise
        first = err
    found = await ctx.gw.list_documents(idempotency_key=key)
    if found:
        return found[0]
    try:
        return await getattr(ctx.gw, method)(draft, idempotency_key=key)
    except BankError as err:
        if err.code in (BankErrorCode.STATUS_UNKNOWN, BankErrorCode.BANK_UNAVAILABLE):
            raise BankError(first.code, first.message, details={**first.details, "attempts": 2}) from err
        raise


async def create_document_once(ctx: OpContext, operation: str, draft: DocumentDraftInput) -> Document:
    key = ctx.idempotency_key(operation, draft.model_dump(mode="json"))
    doc = await _once(ctx, "create_document", draft, key)
    ctx.session.last_document_id = doc.id
    return doc


async def create_payment_once(ctx: OpContext, operation: str, draft: PaymentDraftInput) -> Document:
    key = ctx.idempotency_key(operation, draft.model_dump(mode="json"))
    doc = await _once(ctx, "create_payment_draft", draft, key)
    ctx.session.last_document_id = doc.id
    return doc


def document_result(ctx: OpContext, result: OpResult, doc: Document, brief: str,
                    head: str | None = None) -> OpResult:  # fmt: skip
    """Итог операции-черновика: документ ждёт подтверждения человеком (код или кнопка — решил банк)."""
    f_doc = ctx.facts.text(texts.label("draft_number"), doc.number, step=ctx.step_id, event=ctx.gw.last_event_id)
    result.fact_ids.append(f_doc.id)
    if doc.amount is not None:
        f_amount = ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id,
                                   event=ctx.gw.last_event_id)  # fmt: skip
        result.fact_ids.append(f_amount.id)
        if doc.fee and doc.fee > 0:
            result.fact_ids.append(ctx.facts.money(texts.label("fee"), doc.fee, doc.currency, step=ctx.step_id,
                                                   event=ctx.gw.last_event_id).id)  # fmt: skip
        if doc.total_debit is not None and doc.total_debit != doc.amount:
            result.fact_ids.append(ctx.facts.money(texts.label("total"), doc.total_debit, doc.currency,
                                                   step=ctx.step_id, event=ctx.gw.last_event_id).id)  # fmt: skip
    result.document = doc
    result.brief = brief
    result.summary_key = "confirmation_required"
    result.summary_lines = [x for x in result.summary_lines if x.strip(" .") != brief.strip(" .")]
    # первая строка — что подготовлено и на сколько, теми же числами, что в карточке (docs/19, пункт 2)
    result.summary_lines.insert(0, head or texts.t("summary.document_ready_named", brief=brief.rstrip(" .") + "."))
    result.data_for_model = {"document_id": doc.id, "number": doc.number, "type": doc.type,
                             "status": doc.status.value, "confirmation": doc.confirmation,
                             "note": texts.t("summary.draft_created"), **result.data_for_model}  # fmt: skip
    return result


async def funds_or_error(ctx: OpContext, account: Account, total: Decimal, result: OpResult) -> Decimal | OpResult:
    """Р-13: при нехватке денег черновик не создаётся — называем точную нехватку и варианты.
    Возвращает остаток после списания (для строки «На счёте останется …»)."""
    bal, ev = await ctx.gw.tracked("get_balance", account.id)
    await know_overdraft(ctx, account, bal)
    f_av = ctx.facts.money(texts.label("available_on", account=account.title), bal.available, bal.currency,
                           step=ctx.step_id, event=ev)  # fmt: skip
    result.fact_ids.append(f_av.id)
    if bal.available < total:
        short = q(total - bal.available)
        err = BankError(
            BankErrorCode.INSUFFICIENT_FUNDS,
            details={"available": f"{bal.available:.2f}", "required": f"{total:.2f}", "fee": "0.00"},
        )
        failed = error(
            err,
            account=account.title,
            shortfall=money(short, bal.currency),
            available=money(bal.available, bal.currency),
            required=money(total, bal.currency),
        )
        f_short = ctx.facts.money(texts.label("shortfall"), short, bal.currency, step=ctx.step_id, event=ev,
                                  source="calc", derived_from=[f_av.id])  # fmt: skip
        failed.fact_ids = [f_short.id, f_av.id]
        return failed
    return q(bal.available - total)


async def know_overdraft(ctx: OpContext, account: Account, balance: Balance | None = None) -> Decimal:
    """Сколько в «доступно» этого счёта чужих денег: лимит овердрафта. Где овердрафта к счёту нет — ноль, и банк лишний
    раз не спрашиваем. Нужно, чтобы «останется» говорило о своих деньгах (круг проверяющих 2, п. 54)."""
    found = balance or account.balance
    caps = getattr(ctx.gw, "caps", None)
    feature = caps.feature("overdraft") if caps is not None else None
    if found is None and feature is not None and feature.available:
        try:
            found = await ctx.gw.get_balance(account.id)
        except BankError:
            found = None
    ctx.overdraft = q(found.overdraft) if found is not None and found.overdraft else Z
    return ctx.overdraft


def own_money(ctx: OpContext, available: Decimal) -> Decimal:
    """Свои деньги из «доступно»: без лимита овердрафта. Отрицательное — столько должны банку."""
    return q(available - ctx.overdraft)


def after_fact(ctx: OpContext, result: OpResult, after: Decimal, currency: Currency | str = Currency.BYN, *,
               derived_from: list[str] | None = None, formula: str | None = None) -> Fact:  # fmt: skip
    """Факт «Останется на счёте». С овердрафтом это свои деньги, а «доступно вместе с ним» — отдельный факт: те же числа
    берут ответ, карточка подписи и паспорт."""
    step, label = ctx.step_id, texts.label
    if not ctx.overdraft:
        f = ctx.facts.money(label("balance_after"), after, currency, step=step, event=None, source="calc",
                            derived_from=derived_from, formula=formula)  # fmt: skip
        result.fact_ids.append(f.id)
        return f
    own = own_money(ctx, after)
    f_all = ctx.facts.money(label("available_after"), after, currency, step=step, event=None, source="calc",
                            derived_from=derived_from, formula=formula)  # fmt: skip
    f_lim = ctx.facts.money(label("overdraft_limit"), ctx.overdraft, currency, step=step, event=ctx.gw.last_event_id)
    f = ctx.facts.money(label("own_after"), own, currency, step=step, event=None, source="calc",
                        derived_from=[f_all.id, f_lim.id], formula=f"{f_all.id} − {f_lim.id}")  # fmt: skip
    result.fact_ids += [f.id, f_all.id, f_lim.id]
    if own < 0:
        debt = ctx.facts.money(label("overdraft_debt"), -own, currency, step=step, event=None, source="calc",
                               derived_from=[f.id], formula=f"−{f.id}")  # fmt: skip
        result.fact_ids.append(debt.id)
    return f


def rest_text(after: Decimal, currency: Currency | str = Currency.BYN, overdraft: Decimal = Z) -> str:
    """«На счёте останется …», а с овердрафтом — сколько своих денег и сколько доступно вместе с ним."""
    if not overdraft:
        return texts.t("after_payment.balance", balance_after=money(after, currency))
    own = q(after - overdraft)
    key = "balance_own" if own >= 0 else "balance_debt"
    return texts.t(f"after_payment.{key}", own=money(own, currency), debt=money(-own, currency),
                   balance_after=money(after, currency))  # fmt: skip


def enough_check(ctx: OpContext, available: Decimal, required: Decimal, fact_ids: list[str], *,
                 fee_known: bool = True, **values: Any) -> Check:  # fmt: skip
    """«Денег хватает». С овердрафтом — о своих деньгах, а без него не обойтись — предупреждение: это деньги в долг.
    Комиссию банк заранее не называет (`fee_known` — нет) — сравниваем без неё и так и говорим."""
    values |= {"available": money(available), "required": money(required), "amount": money(required)}
    tail = "" if fee_known else "_no_fee"
    if not ctx.overdraft:
        return check("balance_with_fee", f"passed{tail}", fact_ids, **values)
    own = max(own_money(ctx, available), Z)
    step, ev = ctx.step_id, ctx.gw.last_event_id
    f_own = ctx.facts.money(texts.label("own_available"), own, step=step, event=ev, source="calc")
    values["own"] = money(own)
    if own >= required:
        return check("balance_with_fee", f"passed_own{tail}", [*fact_ids, f_own.id], **values)
    f_loan = ctx.facts.money(texts.label("overdraft_take"), q(required - own), step=step, event=ev, source="calc")
    values["borrow"] = money(q(required - own))
    return check("balance_with_fee", f"warning_overdraft{tail}", [f_loan.id, f_own.id, *fact_ids], **values)


def balance_text(after: Decimal, currency: Currency | str = Currency.BYN, *, amount: Decimal | None = None,
                 fee: Decimal | None = None, total: Decimal | None = None, overdraft: Decimal = Z) -> str:  # fmt: skip
    """«Сумма 228,50 + комиссия банка 1,20 = спишется 229,70 BYN. На счёте останется …» — те же числа, что в карточке
    подписи (docs/19, пункт 2). Комиссии нет — только остаток: спишется ровно названная сумма."""
    if amount is not None and fee is not None and fee > 0 and overdraft:
        head = texts.t("after_payment.breakdown_sum", amount=format_amount(amount), fee=format_amount(fee),
                       total=money(total if total is not None else q(amount + fee), currency))  # fmt: skip
        return f"{head} {rest_text(after, currency, overdraft)}"
    if amount is not None and fee is not None and fee > 0:
        return texts.t("after_payment.breakdown", amount=format_amount(amount), fee=format_amount(fee),
                       total=money(total if total is not None else q(amount + fee), currency),
                       balance_after=money(after, currency))  # fmt: skip
    return rest_text(after, currency, overdraft)


def remaining_line(ctx: OpContext, result: OpResult, after: Decimal, currency: Currency | str = Currency.BYN,
                   doc: Document | None = None) -> None:  # fmt: skip
    """Строка «На счёте останется …» — как у платежа контрагенту; с документом — и разбор «сумма + комиссия»."""
    after_fact(ctx, result, after, currency)
    amount = doc.amount if doc is not None else None
    fee = doc.fee if doc is not None else None
    total = doc.total_debit if doc is not None else None
    line = balance_text(after, currency, amount=amount, fee=fee, total=total, overdraft=ctx.overdraft)
    if doc is not None and amount is not None and fee_of(doc) == (None, None):
        line = f"{line} {texts.t('after_payment.fee_unknown')}"  # банк комиссию не назвал — это не «комиссии нет»
    result.summary_lines.append(line)


def bank_error_result(err: BankError, **values: Any) -> OpResult:
    return OpResult(status="error", error=explain_bank_error(err, values=values))


def set_view(ctx: OpContext, result: OpResult, headline: str | None, table: list[str] | None = None,
             total: str | None = None, period: tuple[date, date] | None = None,
             file_name: str | None = None) -> None:  # fmt: skip
    """Раскладка ответа-чтения (AgentResponse.view): главное число, строки таблицы, итог — ссылками на факты.
    Собирает код операции, интерфейс не угадывает."""
    from apps.common.agent_response import ResponseView

    head = ctx.facts.by_id(headline) if headline else None
    result.view = ResponseView(
        headline_fact_id=headline,
        headline_label=head.label if head else "",
        table_fact_ids=[f for f in (table or []) if f],
        total_fact_id=total,
        period_text=f"{format_date(period[0])}–{format_date(period[1])}" if period else None,
        file_name=file_name,
    )


async def last_payment_in_category(ctx: OpContext, category: str, phrase: str | None = None) -> Any:
    """Последний платёж этой категории (аренда и т. п.) за период или за 120 дней: получатель — из данных банка."""
    from datetime import timedelta

    accounts, _ = await ctx.gw.tracked("list_accounts")
    acc = next((a for a in accounts if a.is_default), accounts[0] if accounts else None)
    if acc is None:
        return None
    if phrase:
        period = period_of(ctx, phrase, None, None)
        a, b = (period.date_from, period.date_to) if period.explicit else (ctx.today - timedelta(days=120), ctx.today)
    else:
        a, b = ctx.today - timedelta(days=120), ctx.today
    rows, _ = await ctx.gw.tracked("list_transactions_by_category", acc.id, a, b, category)
    rows = [t for t in rows if t.direction == "debit" and t.counterparty_id]
    return max(rows, key=lambda t: t.booked_at) if rows else None


async def payee_by_category(ctx: OpContext, category: str, phrase: str | None, operation: str) -> Any:
    """Последний платёж по статье. Поставщиков много: «поставщику досок», «за лак» — не имя, последний из них наугад не
    берётся: спрашиваем, первым — тот, чьё назначение похоже на слова человека. Аренда и налоги — как раньше."""
    tr = await last_payment_in_category(ctx, category, phrase)
    if tr is None or category not in ("supplier", "other"):
        return tr
    from datetime import timedelta

    accounts, _ = await ctx.gw.tracked("list_accounts")
    acc = next((a for a in accounts if a.is_default), accounts[0])
    since = ctx.today - timedelta(days=120)
    rows, _ = await ctx.gw.tracked("list_transactions_by_category", acc.id, since, ctx.today, category)
    paid = [t for t in rows if t.direction == "debit" and t.counterparty_id]
    paid.sort(key=lambda t: t.booked_at, reverse=True)
    if len({t.counterparty_id for t in paid}) <= 1:
        return tr
    from apps.agent.core.references import spoken
    from apps.agent.tools.ops.counterparty import _ask_whom, option_for

    def stems(text: str) -> set[str]:
        return {w[:5] for w in re.findall(r"[а-я]{4,}", spoken(text)) if not COMMON_WORD_RE.match(w)}

    words = stems(ctx.session.message or "")
    about = [str(t.counterparty_id) for t in paid if words & stems(t.purpose or "")]
    asked = await _ask_whom(ctx, OpResult())
    if asked.clarification is not None:
        asked.clarification.operation = operation
        first = [await ctx.gw.get_counterparty(i) for i in list(dict.fromkeys(about))[:2]]
        shown = {c.id for c in first}
        rest = [o for o in asked.clarification.options if (o.payload or {}).get("counterparty_id") not in shown]
        for c in first:
            ctx.labeler.register_counterparty(c.name, c.unp, c.iban)
        if first:
            frequent = [o for o in rest if (o.payload or {}).get("counterparty_id")][: 3 - len(first)]
            known = [option_for(c, i) for i, c in enumerate(first, start=1)] + frequent
            options = [o.model_copy(update={"id": f"o{i}"}) for i, o in enumerate(known, start=1)]
            asked.clarification.options = options + [o for o in rest if (o.payload or {}).get("action") == "other"]
    return asked


COMMON_WORD_RE = re.compile(
    r"(?:опла|запл|плат|пере|сдел|нужн|надо|хочу|прош|сумм|деньг|рубл|поставщ|товар|матери|мастер|добр|пожал|здрав|"
    r"числ|кажд|месяц|счет|договор|чтоб|было|были|этот|тогда|такую|самую)"
)


async def last_counterparty_in_category(ctx: OpContext, category: str, phrase: str | None = None) -> str | None:
    tr = await last_payment_in_category(ctx, category, phrase)
    return tr.counterparty_id if tr else None


def last4(masked: str) -> str:
    return masked.replace("*", "").strip()[-4:]


def sum_money(values: Any) -> Decimal:
    return q(sum(values, Z))


NEW_YEAR_RE = re.compile(r"(?<![а-я])(?:нов(?:ого|ый|ому|ага|ы)\s+год|нг(?![а-я]))")


def _month_end(low: str, today: date) -> date | None:
    """«в декабре», «до конца января», «за декабрь» — последний день этого месяца, ближайшего с сегодняшнего."""
    import calendar

    from apps.agent.tools.periods import BY_MONTH_STEMS, MONTH_STEMS

    for stems in (MONTH_STEMS, BY_MONTH_STEMS):
        for i, stem in enumerate(stems, start=1):
            if re.search(r"(?<![а-я])" + (r"ма[еяй](?![а-я])" if stem == "ма" else stem + r"[а-я]{0,4}(?![а-я])"), low):
                year = today.year if i >= today.month else today.year + 1
                return date(year, i, calendar.monthrange(year, i)[1])
    return None


def named_target(message: str | None, today: date) -> date | None:
    """Дата «до когда», которую назвал сам человек: «до Нового года», «в декабре». Не назвал — None."""
    low = (message or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    if NEW_YEAR_RE.search(low):
        return date(today.year, 12, 31)
    return _month_end(low, today)


def target_date(phrase: str | None, explicit: date | None, today: date) -> date:
    """Дата «до когда»: названная, «до конца месяца» (по умолчанию), «до пятницы», «до конца недели/года»."""
    import calendar
    import re
    from datetime import timedelta

    if explicit is not None:
        return explicit
    low = (phrase or "").lower().replace("ё", "е")
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", low)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    if "пятниц" in low or "конца недели" in low:
        return today + timedelta(days=(4 - today.weekday()) % 7)
    m = re.search(r"конца\s+(\d{4})\s*(?:года|г\b)", low)
    if m:
        return date(int(m.group(1)), 12, 31)
    if "конца года" in low or NEW_YEAR_RE.search(low):
        return date(today.year, 12, 31)
    if (month := _month_end(low, today)) is not None:
        return month
    m = re.search(r"через\s+(\d{1,3})\s+д", low)
    if m:
        return today + timedelta(days=int(m.group(1)))
    return date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])


def clarify_amount(ctx: OpContext, cp: Counterparty, operation: str) -> OpResult:
    """Суммы нет — вопрос, а не догадка (Р-09). Вариант «как в прошлый раз» — если банк знает обычную сумму."""
    options: list[Option] = []
    if cp.usual_amount is not None and cp.last_payment_at is not None:
        options.append(Option(id="o1", label=texts.t("clarify.amount.option_usual", amount=money(cp.usual_amount)),
                              payload={"amount": f"{cp.usual_amount:.2f}"}))  # fmt: skip
    options.append(Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"}))
    question = texts.t("clarify.amount.question", counterparty=cp.name)
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="amount", question=question, reason=texts.t("clarify.amount.why"), options=options,
        operation=operation))  # fmt: skip


def ask_amount(operation: str, key: str) -> OpResult:
    """Суммы нет, получателя-контрагента тоже нет (перевод себе, депозит): вопрос словами, без вариантов (Р-09)."""
    question = texts.t(f"clarify.amount.{key}")
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="amount", question=question, reason=texts.t("clarify.amount.why"), options=[],
        operation=operation))  # fmt: skip


def clarify_purpose(operation: str) -> OpResult:
    question = texts.t("clarify.purpose.question")
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="purpose", question=question, reason=texts.t("clarify.purpose.why"), options=[],
        operation=operation))  # fmt: skip

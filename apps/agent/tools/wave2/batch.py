"""Операция 15: пакетная оплата с условием (DRAFT). «Оплати всё со сроком до пятницы, но оставь 2 000»:
отбор считает код в Decimal (комиссию каждой строки даёт банк в предпроверке), итог пакета сверяет банк.
В ответе — что вошло, что не вошло и почему. Один пакет — одно подтверждение кодом."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools import conditions, repeats
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.cost import fee_of
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    Z,
    amount_of,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    know_overdraft,
    money,
    pick_account,
    remaining_line,
    target_date,
    wlabel,
    wt,
)
from apps.agent.tools.wave2.forecast import linked_to, waiting_documents
from apps.common.agent_response import Assumption, Check, Option
from apps.common.bank import Account, BankError, BankErrorCode, DocumentDraftInput, PaymentDraftInput
from apps.common.money import Currency, format_date, q
from apps.common.operations import RiskClass

# «но оставь 2 000», «чтобы осталось не меньше 500 на счёте» — запас на счёте, а не условие о получателях
KEEP_RE = re.compile(
    r"(?:(?<![а-я])(?:но|и|а|чтобы|только)\s+)*(?:на\s+счете\s+)?(?<![а-я])(?:остав\w*|остал\w*|остан\w*|сохран\w*)"
    r"(?:\s+(?:мне|на\s+счете|не\s+меньше|минимум|хотя\s+бы|запас))*\s*\d[\d ]*(?:[.,]\d+)?\s*(?:byn|руб\w*)?"
    r"(?:\s+на\s+счете)?",
    re.IGNORECASE,
)


# «але пакінь 2 000», «только 2 000 не трогай»: то же самое — но только если запас на самом деле учтён
_SUM = r"\d[\d ]*(?:[.,]\d+)?\s*(?:тыс\w*\s*)?(?:byn|руб\w*)?(?:\s+на\s+(?:счете|рахунку))?"
_HANDS_OFF = r"не\s+(?:трога|трать|трати|чапа|крана)\w*"
KEEP_TOO_RE = re.compile(
    r"(?:(?<![а-я])(?:но|и|а|чтобы|только|але|каб|тольк[iіи])\s+)*(?:"
    rf"(?<![а-я])(?:пак[iіи]н\w*|заста[лн]\w*|{_HANDS_OFF})(?:\s+(?:мне|на\s+счете|не\s+менш\w*))*\s*{_SUM}"
    rf"|{_SUM}\s*(?:{_HANDS_OFF}|остав(?:ь|ьте|им|ить)|пак[iіи]н\w*))",
    re.IGNORECASE,
)


class PaymentBatchInput(OpInput):
    due_before: date | None = Field(default=None, description="Оплатить счета со сроком не позже этой даты")
    period: str | None = Field(default=None, description="Словами: «до пятницы», «до конца месяца»")
    keep_min: str | None = Field(default=None, description="Сколько оставить на счёте: «2 000»")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…")


async def create_payment_batch(ctx: OpContext, args: PaymentBatchInput) -> OpResult:
    result = OpResult()
    step = ctx.step_id
    until = target_date(args.period, args.due_before, ctx.today)
    phrase = args.period or format_date(until)
    period_text = texts.t("assumptions.period", phrase=phrase, date_from=format_date(ctx.today),
                          date_to=format_date(until))  # fmt: skip
    result.assumptions.append(Assumption(kind="period", text=period_text))
    keep = amount_of(ctx, args.keep_min, allow_zero=True, resolved_key=None, operation="create_payment_batch")
    if isinstance(keep, OpResult):
        return keep
    keep = keep or Z
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_payment_batch", result)
    if isinstance(acc, OpResult):
        return acc
    bal, ev_bal = await ctx.gw.tracked("get_balance", acc.id)
    await know_overdraft(ctx, acc, bal)
    invoices, ev_inv = await ctx.gw.tracked("list_invoices", "incoming", status="unpaid", due_before=until)
    invoices = sorted((i for i in invoices if i.currency.value == acc.currency.value),
                      key=lambda i: (i.due_date, i.amount - i.paid_amount, i.id))  # fmt: skip
    skip, only, odd = await _by_words(ctx, keep)
    if odd:
        label = wt("clarify.batch_condition.as_is", count=len(invoices))
        option = Option(id="o1", label=label, payload={"batch_plain": "yes"})
        other = Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})
        ctx.facts.count(wlabel("batch_count"), len(invoices), step=step, event=ev_inv)
        return clarify("other", "batch_condition", [option, other], "create_payment_batch", words=odd,
                       count=len(invoices))  # fmt: skip
    # документы, которые уже ждут подписи: деньги ещё на счёте, но обещаны. Условие «оставить не меньше» — с ними
    waiting, ev_wait = await waiting_documents(ctx, acc.id)
    waiting = [d for d in waiting if not (d.trace_id and d.trace_id == ctx.trace_id)]  # повтор вызова в этом же ходе
    pending = q(sum((d.total_debit or d.amount or Z for d in waiting), Z))
    prepared = {i: d for d in reversed(waiting) for i in linked_to([d], "invoice_id")}
    held = pending if keep > 0 else Z
    budget = q(bal.available - held - keep)
    f_av = ctx.facts.money(texts.label("available_on", account=acc.title), bal.available, step=step, event=ev_bal)
    f_keep = ctx.facts.money(wlabel("keep_min"), keep, step=step, event=None, source="user")
    minus = [f_keep.id]
    if pending:
        f_wait = ctx.facts.money(wlabel("expected_waiting"), pending, step=step, event=ev_wait, source="calc")
        result.fact_ids.append(f_wait.id)
        minus = [f_keep.id, f_wait.id] if held else minus
    f_budget = ctx.facts.money(wlabel("budget_for_batch"), budget, step=step, event=None, source="calc",
                               derived_from=[f_av.id, *minus], formula=f"{f_av.id} − {' − '.join(minus)}")  # fmt: skip
    result.fact_ids += [f_av.id, f_keep.id, f_budget.id]
    included: list[tuple] = []
    excluded: list[tuple] = []
    spent = Z
    for inv in invoices:
        rest = q(inv.amount - inv.paid_amount)
        cp = await ctx.gw.get_counterparty(inv.counterparty_id)
        if cp.id in skip or (only and cp.id not in only):
            excluded.append((inv, cp, rest, wt("excluded_reasons.by_word")))
            continue
        if "suspicious_content" in inv.flags:
            excluded.append((inv, cp, rest, wt("excluded_reasons.suspicious")))
            continue
        if inv.id in prepared:
            excluded.append((inv, cp, rest, wt("excluded_reasons.waiting", number=prepared[inv.id].number)))
            continue
        draft = PaymentDraftInput(from_account_id=acc.id, counterparty_id=cp.id, amount=rest, currency=Currency.BYN,
                                  purpose=_purpose(inv), invoice_id=inv.id)  # fmt: skip
        try:
            pre = await ctx.gw.precheck_payment(draft)
        except BankError:
            excluded.append((inv, cp, rest, wt("excluded_reasons.no_counterparty")))
            continue
        if spent + pre.total_debit > budget:
            excluded.append((inv, cp, rest, wt("excluded_reasons.no_money")))
            continue
        spent += pre.total_debit
        included.append((inv, cp, rest, pre.total_debit))
    for inv, cp, rest, _ in included:
        result.summary_lines.append(wt("steps.batch_included", counterparty=cp.name, amount=money(rest),
                                       invoice_number=inv.number, due_date=format_date(inv.due_date)))  # fmt: skip
    for inv, cp, rest, reason in excluded:
        result.summary_lines.append(wt("steps.batch_excluded", counterparty=cp.name, amount=money(rest),
                                       invoice_number=inv.number, reason=reason))  # fmt: skip
    result.checks += await _repeat_checks(ctx, acc, included)
    f_exc = ctx.facts.count(wlabel("excluded_count"), len(excluded), step=step, event=ev_inv, source="calc")
    result.fact_ids.append(f_exc.id)
    already = _already_line(ctx, prepared, [inv for inv, *_ in excluded if inv.id in prepared], ev_wait)
    if not included and already and all(reason != wt("excluded_reasons.no_money") for *_, reason in excluded):
        result.summary_lines.insert(0, already)  # платить больше нечего: дело не в деньгах
        result.brief = already
        return result
    if not included:
        err = BankError(BankErrorCode.INSUFFICIENT_FUNDS, details={"available": f"{budget:.2f}"})
        failed = bank_error_result(err, available=money(budget), account=acc.title)
        if failed.error is not None:
            # почему ничего не вошло: после оплаты нужно оставить запас, а в остаток не помещается ни один счёт
            key = "error_parts.batch_keep" if keep > 0 else "error_parts.batch_nothing"
            failed.error.why = texts.t(key, available=money(bal.available), keep_min=money(keep),
                                       budget=money(max(budget, Z)))  # fmt: skip
            if held:
                failed.error.why += " " + _waiting_line(ctx, waiting, pending, None, ev_wait)
            if already:
                failed.error.why += " " + already
        failed.summary_lines, failed.fact_ids = result.summary_lines, result.fact_ids
        return failed
    total = q(sum((rest for _, _, rest, _ in included), Z))
    items = [{"counterparty_id": cp.id, "amount": f"{rest:.2f}", "purpose": _purpose(inv), "invoice_id": inv.id}
             for inv, cp, rest, _ in included]  # fmt: skip
    draft = DocumentDraftInput(type="payment_batch", from_account_id=acc.id, amount=total, currency=Currency.BYN,
                               details={"items": items})  # fmt: skip
    try:
        doc = await create_document_once(ctx, "create_payment_batch", draft)
    except BankError as err:
        return bank_error_result(err, account=acc.title)
    f_cnt = ctx.facts.count(wlabel("batch_count"), len(items), step=step, event=ctx.gw.last_event_id)
    result.fact_ids.append(f_cnt.id)
    debit = doc.total_debit if doc.total_debit is not None else total
    brief = texts.t("operations.create_payment_batch.brief", count=len(items), amount=money(debit),
                    excluded_count=len(excluded))  # fmt: skip
    head = texts.t("summary.batch_partial" if excluded else "summary.batch_ready", amount=money(debit),
                   count=len(items))  # fmt: skip
    known = fee_of(doc, total) != (None, None)
    result.summary_lines.insert(0, wt(f"briefs.{'batch_total' if known else 'batch_total_no_fee'}", amount=money(total),
                                      fee=money(doc.fee), total=money(debit)))  # fmt: skip
    remaining_line(ctx, result, q(bal.available - debit), doc=doc)
    if pending:
        rest = q(bal.available - debit - pending)
        result.summary_lines.insert(0 if already else 1, _waiting_line(ctx, waiting, pending, rest, ev_wait))
    result.data_for_model = {"count": len(items), "total": f"{total:.2f}", "excluded": len(excluded),
                             "budget": f"{budget:.2f}"}  # fmt: skip
    result = document_result(ctx, result, doc, brief, head=head)
    if already:  # что уже ждёт подписи, человек видит в самом ответе, а не в списке под ним
        result.summary_lines.insert(1, already)
        result.keep_lines, result.keep_template = 3 if pending else 2, True
    return result


async def _by_words(ctx: OpContext, keep: Decimal) -> tuple[set[str], set[str], str]:
    """«кроме лаккраски», «только стеклодекору»: кого не платить, кому одному платить и условие, которого код не понял.
    «но оставь 2 000» — запас на счёте, он считается отдельно."""
    from apps.agent.core import payees

    lines = [line for line in (ctx.session.message or "").split("\n") if line.strip()] or [""]
    cond = "" if ctx.session.resolved.get("batch_plain") else conditions.tail(lines[-1] if len(lines) > 1 else lines[0])
    if KEEP_RE.search(cond.replace("ё", "е")):
        cond = conditions.tail(KEEP_RE.sub(" ", cond.replace("ё", "е")))  # «…, но оставь 2 000» — запас, он уже учтён
    if keep > 0 and KEEP_TOO_RE.search(cond):
        cond = conditions.tail(KEEP_TOO_RE.sub(" ", cond))
    if not cond:
        return set(), set(), ""
    try:
        found = payees.mentions(cond, await ctx.gw.directory())
    except BankError:
        return set(), set(), cond
    ids = {(m.one or m.cps[0]).id for m in found if m.one is not None or len(m.cps) == 1}
    names = [c.name for m in found for c in m.cps]
    strange = [w for w in conditions.left(cond, *names) if not re.match(r"счет|оплат|плат", w)]
    if not ids or strange:
        return set(), set(), cond
    return (ids, set(), "") if conditions.DROP_RE.search(cond.lower().replace("ё", "е")) else (set(), ids, "")


def _waiting_line(ctx: OpContext, waiting: list, pending: Decimal, rest: Decimal | None, event: str | None) -> str:
    """«Ещё ждут вашей подписи 1 272,40 BYN (№ 163, № 166): с ними останется …» — остаток после всего, что подпишут."""
    numbers = ", ".join(f"№ {d.number}" for d in waiting)  # все: сумма рядом — за все
    for d in waiting:
        ctx.facts.text(texts.label("doc_number"), d.number, step=ctx.step_id, event=event)
    if rest is None:
        return wt("steps.batch_waiting", amount=money(pending), numbers=numbers)
    label = texts.label("shortfall") if rest < 0 else wlabel("after_waiting")
    ctx.facts.money(label, abs(rest), step=ctx.step_id, event=None, source="calc")
    key = "steps.batch_waiting_rest" if rest >= 0 else "steps.batch_waiting_short"
    return wt(key, amount=money(pending), numbers=numbers, rest=money(abs(rest)))


def _already_line(ctx: OpContext, prepared: dict, invoices: list, event: str | None) -> str:
    """«Второй раз не беру — уже ждут вашей подписи: счета № 118, № 77 в пакете № 160». Нет таких — пусто."""
    rows: dict[str, tuple] = {}
    for inv in invoices:
        doc = prepared[inv.id]
        rows.setdefault(doc.id, (doc, []))[1].append(inv.number)
        ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=event)
        ctx.facts.text(texts.label("invoice_number"), inv.number, step=ctx.step_id, event=event)
    items = []
    for doc, numbers in rows.values():
        place = "pack" if doc.type == "payment_batch" else "doc"
        key = f"steps.batch_already_{place}_{'one' if len(numbers) == 1 else 'many'}"
        items.append(wt(key, invoices=", ".join(f"№ {n}" for n in numbers), number=doc.number))
    return wt("steps.batch_already", items="; ".join(items)) if items else ""


async def _repeat_checks(ctx: OpContext, acc: Account, included: list[tuple]) -> list[Check]:
    """Столько же этому получателю уже платили — предупреждение по каждой такой строке: платёж не блокируем."""
    data = await repeats.read(ctx, acc.id) if included else None
    out: list[Check] = []
    for inv, cp, rest, _ in included if data is not None else []:
        past = repeats.look(*data, cp_id=cp.id, amount=rest, today=ctx.today, purpose=_purpose(inv),
                            days=int(ctx.settings.policy_duplicate_days), exclude=repeats.skipped(ctx))  # fmt: skip
        if past.kind:
            found = repeats.check_of(ctx, past, rest)
            out.append(found.model_copy(update={"text": f"{cp.name}: {found.text}"}))
    return out


def _purpose(inv) -> str:
    return texts.t("purpose_templates.invoice", invoice_number=inv.number,
                   invoice_date=format_date(inv.issued_at))[:210]  # fmt: skip


OPERATION = Operation(
    name="create_payment_batch",
    catalog_no=15,
    risk=RiskClass.DRAFT,
    input_model=PaymentBatchInput,
    handler=create_payment_batch,
    description_for_model=(
        "Пакет платежей по неоплаченным входящим счетам со сроком до даты, с условием «оставить на счёте не "
        "меньше N». Отбор и суммы считает код, комиссию — банк; один пакет подписывается одним кодом. "
        "Вызывай на «оплати всё со сроком до пятницы, но оставь 2 000»."
    ),
    section="payments",
    wave=2,
    example="Оплати всё со сроком до пятницы, но оставь 2 000",
    intent=(
        # «все счета» и «до пятницы» — только рядом с просьбой оплатить: «входящие счета со сроком до пятницы» —
        # вопрос, а не платёж (haiku-3, H-252: пакет, которого не просили)
        r"оплати\s+вс[её]|аплаци\s+усе|закрой\s+все|(о|за)плат\w*\s+(мне\s+)?все\s+(входящ\w+\s+)?счета"
        r"|пакет\w*(?!\s+(услуг|паслуг))|сразу\s+несколько|оплати\s+(их|эти)"
        r"|(оплат|заплат|закр|погас|аплац)\w*[^.?!]{0,40}(до|да)\s+пятниц"
    ),
)

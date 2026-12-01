"""Операция 17: выплаты сотрудникам (DRAFT, кодом). «Как в прошлом месяце» — суммы прошлой выплаты из банка;
итог считает код в Decimal, банк сверяет его с суммой строк."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи и тексты

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from pydantic import Field

from apps.agent import texts
from apps.agent.core.references import spoken
from apps.agent.tools import conditions, repeats
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.payee_match import is_latin, to_cyrillic
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    Z,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    know_overdraft,
    money,
    pick_account,
    remaining_line,
    wlabel,
    wlist,
    wt,
)
from apps.common.agent_response import Assumption, Check, Option
from apps.common.bank import BankError, BankErrorCode, DocumentDraftInput
from apps.common.money import Currency, format_date, q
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


_MONTH = r"(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр|студзен|лют|сакавик|красавик|травен|чэрвен|липен|жнивен|верас|кастрычник|листапад|снежан)\w*"
# «как в прошлом месяце», «столько же, что за октябрь» — это о суммах, а не о том, за какой месяц платят
AS_BEFORE_RE = re.compile(r"(?<![а-я])(?:как|так\s+же|столько\s+же|што|что|як)\s+(?:и\s+)?(?:у|в|за)\s+(?:прошл|минул|мінул|предыдущ|" + _MONTH + r")\w*(?:\s+месяц\w*)?")
SAID_MONTH_RE = re.compile(r"(?<![а-я])(?:за|в|у|на)\s+(?:этот\s+|гэты\s+|прошл\w+\s+|минул\w+\s+|текущ\w+\s+|предыдущ\w+\s+)?(?:" + _MONTH + r"(?:\s+20\d\d)?|месяц(?![а-я]))")


def said_month(ctx: OpContext, phrase: str | None) -> str | None:
    """Месяц, который назвал человек: «зарплату за ноябрь». Не назвал — None, что бы ни подставила модель."""
    chosen = ctx.session.resolved.get("salary_period")
    if chosen:
        return str(chosen)
    human = [m for m in [*(ctx.session.human_messages or [])[-2:], ctx.session.message or ""] if m and m.strip()]
    if not human:
        return phrase  # операцию вызвали напрямую, не из чата: сверять не с чем
    for text in reversed(human):
        found = SAID_MONTH_RE.search(AS_BEFORE_RE.sub(" ", spoken(to_cyrillic(text) if is_latin(text) else text)))
        if found:
            return found.group(0)
    return None


def _key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def _named(period: str) -> str:
    return f"{wlist('months')[int(period[5:]) - 1]} {period[:4]}"


async def _paid(ctx: OpContext, account_id: str) -> tuple[dict[str, tuple[date, Decimal]], dict[str, str]]:
    """За какие месяцы зарплата уже ушла или подписана (месяц → день и сумма) и за какие черновик ждёт подписи."""
    paid: dict[str, tuple[date, Decimal]] = {}
    waiting: dict[str, str] = {}
    try:
        rows = await ctx.gw.list_transactions_by_category(
            account_id, ctx.today - timedelta(days=repeats.HISTORY_DAYS), ctx.today, "salary"
        )
        docs = await ctx.gw.list_documents_by_type("salary", limit=50)
    except (BankError, AttributeError):
        return paid, waiting
    for t in rows:
        if (m := repeats.PERIOD_RE.search(t.purpose or "")) and t.direction == "debit":
            key = _key(int(m.group(2)), repeats.MONTHS_NOM.index(m.group(1).lower()) + 1)
            paid[key] = (t.booked_at.date(), t.amount)
    for d in docs:
        key = str((d.details or {}).get("period") or "")
        if key and d.status in repeats.PAID:
            paid.setdefault(key, (d.created_at.date(), d.amount or Z))
        elif key and d.status in repeats.WAITING:
            waiting.setdefault(key, d.number)
    return paid, waiting


def _ask_again(ctx: OpContext, period: str, when: date, amount: Decimal, free: str | None) -> OpResult:
    """Зарплату за этот месяц уже выплатили: один вопрос, всё ли равно готовить."""
    values = {"period": _named(period), "date": format_date(when), "amount": money(amount)}
    options = []
    if free is not None:
        label = wt("clarify.salary_again.other_month", period=_named(free))
        options.append(Option(id="o1", label=label, payload={"salary_period": free}))
    options.append(Option(id="again", label=wt("clarify.salary_again.again", **values),
                          payload={"salary_period": period, "salary_again": "yes"}))  # fmt: skip
    ctx.facts.date(texts.label("same_payment_date"), when, step=ctx.step_id, event=ctx.gw.last_event_id)
    ctx.facts.money(texts.label("same_payment"), amount, step=ctx.step_id, event=ctx.gw.last_event_id)
    return clarify("other", "salary_again", options, "create_salary_payment", **values)


def _condition(ctx: OpContext, staff: list[tuple[str, str, Decimal]]) -> str:
    """Что человек изменил в ведомости: ответ на «кому и сколько?» или слова рядом с «как в прошлый раз». Ничего — пусто."""
    first, *answers = [line for line in (ctx.session.message or "").split("\n") if line.strip()] or [""]
    said = answers[-1] if answers else ""
    if said and (ctx.session.resolved.get("salary_change") or conditions.people(said, staff).changes):
        return said.strip()
    return conditions.tail(first)


def _ask_condition(ctx: OpContext, cond: str, asked: conditions.Asked, staff: list[tuple[str, str, Decimal]], total: Decimal) -> OpResult:
    """Условие учесть не можем: документа нет, человек решает — как в прошлый раз или с другими суммами."""
    names = [name.split()[0] for _, name, _ in staff]
    listed = ", ".join(names[:3]) if len(names) != 2 else wt("salary_change.and", first=names[0], second=names[1])
    if len(names) > 3:
        listed = wt("salary_change.more", names=listed, count=len(names) - 3)
    ctx.facts.money(wlabel("salary_total"), total, step=ctx.step_id, event=ctx.gw.last_event_id, source="calc")
    options = [
        Option(id="o1", label=wt("clarify.salary_condition.as_before", total=money(total)), payload={"salary_plain": "yes"}),
        Option(id="o2", label=wt("clarify.salary_condition.change"), payload={"salary_change": "yes"}),
    ]
    key = "salary_nobody" if asked.unknown else "salary_condition"
    return clarify("other", key, options, "create_salary_payment", names=listed, who=asked.unknown[:1].upper() + asked.unknown[1:], words=cond, total=money(total))


async def create_salary_payment(ctx: OpContext, args: SalaryInput) -> OpResult:
    result = OpResult()
    acc = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_salary_payment", result)
    if isinstance(acc, OpResult):
        return acc
    paid, waiting = await _paid(ctx, acc.id)
    said = said_month(ctx, args.period)
    period, month_name, phrase = month_of(ctx, said)
    this = _key(ctx.today.year, ctx.today.month)
    if said is None and period in paid and this not in paid:
        # месяц не назван, а за прошлый уже выплачено: второй раз за него не готовим, следующий по порядку — этот
        text = wt("assumptions_salary.next", paid=month_name, date=format_date(paid[period][0]), period=_named(this))
        period, month_name = this, _named(this)
        result.assumptions.append(Assumption(kind="period", text=text))
    elif not ctx.session.resolved.get("salary_period"):
        text = wt("assumptions_salary.period", phrase=phrase, period=month_name)
        result.assumptions.append(Assumption(kind="period", text=text))
    if period in paid:
        when, sum_ = paid[period]
        if not ctx.session.resolved.get("salary_again"):
            return _ask_again(ctx, period, when, sum_, this if this not in paid and this != period else None)
        text = texts.t("checks.salary_month.warning", period=month_name, date=format_date(when), amount=money(sum_))
        result.checks.append(Check(code="salary_month", result="warning", text=text, source="policy"))
        result.summary_lines.append(text)
        ctx.facts.date(texts.label("same_payment_date"), when, step=ctx.step_id, event=ctx.gw.last_event_id)
        ctx.facts.money(texts.label("same_payment"), sum_, step=ctx.step_id, event=ctx.gw.last_event_id)
    elif period in waiting:
        text = texts.t("checks.salary_month.warning_pending", period=month_name, doc_number=waiting[period])
        result.checks.append(Check(code="salary_month", result="warning", text=text, source="policy"))
        result.summary_lines.append(text)
        ctx.facts.text(texts.label("doc_number"), waiting[period], step=ctx.step_id, event=ctx.gw.last_event_id)
    employees, ev = await ctx.gw.tracked("list_employees")
    employees = [e for e in employees if e.salary > 0]
    if not employees:
        return bank_error_result(BankError(BankErrorCode.NOT_FOUND, details={"entity": "employee"}))
    step = ctx.step_id
    before = q(sum((e.salary for e in employees), Z))
    staff = [(e.id, e.name, e.salary) for e in employees]
    pay: dict[str, Decimal] = {e.id: e.salary for e in employees}
    changed: list[str] = []
    cond = _condition(ctx, staff)
    if cond and ctx.session.resolved.get("salary_plain"):
        result.summary_lines.append(wt("salary_change.skipped", words=cond))  # «как в прошлый раз» выбрал человек
    elif cond or ctx.session.resolved.get("salary_change"):
        asked = conditions.people(cond, staff) if cond else conditions.Asked()
        if ctx.session.resolved.get("salary_change") and not asked.clear and not (ctx.session.message or "").count("\n"):
            return clarify("other", "salary_sums", [], "create_salary_payment", example=employees[0].name.split()[0])
        if not asked.clear:
            return _ask_condition(ctx, cond, asked, staff, before)
        for e in employees:
            new = asked.changes.get(e.id, e.salary)
            if new == e.salary:
                continue
            key = "salary_change.out" if new is None else "salary_change.line"
            changed.append(wt(key, employee=e.name, amount=money(new or Z), was=money(e.salary)))
            pay[e.id] = new or Z
        result.summary_lines += changed
    employees = [e for e in employees if pay[e.id] > 0]
    total = q(sum((pay[e.id] for e in employees), Z))
    if changed:
        ctx.facts.money(wlabel("salary_total"), before, step=step, event=ev, source="calc")
        text = texts.t("checks.salary_changes.warning", words=" ".join(changed))
        result.checks.append(Check(code="salary_changes", result="warning", text=text, source="policy"))
    for e in employees:
        f = ctx.facts.money(wlabel("salary_line", employee=e.name), pay[e.id], step=step, event=ev)
        result.fact_ids.append(f.id)
        if pay[e.id] == e.salary:
            result.summary_lines.append(wt("steps.salary_line", employee=e.name, amount=money(e.salary)))
        else:
            ctx.facts.money(wlabel("salary_before", employee=e.name), e.salary, step=step, event=ev)
    bal, ev_bal = await ctx.gw.tracked("get_balance", acc.id)
    await know_overdraft(ctx, acc, bal)
    if bal.available < total:
        err = BankError(
            BankErrorCode.INSUFFICIENT_FUNDS,
            details={"available": f"{bal.available:.2f}", "required": f"{total:.2f}", "fee": "0.00"},
        )
        return bank_error_result(err, account=acc.title)
    items = [{"employee_id": e.id, "amount": f"{pay[e.id]:.2f}"} for e in employees]
    draft = DocumentDraftInput(type="salary", from_account_id=acc.id, amount=total, currency=Currency.BYN,
                               details={"period": period, "items": items})  # fmt: skip
    try:
        doc = await create_document_once(ctx, "create_salary_payment", draft)
    except BankError as err:
        return bank_error_result(err, account=acc.title)
    f_cnt = ctx.facts.count(wlabel("employees_count"), len(items), step=step, event=ev)
    result.fact_ids.append(f_cnt.id)
    remaining_line(ctx, result, q(bal.available - (doc.total_debit or total)), doc=doc)
    key = "briefs.salary_changed" if changed else ""
    brief = wt(key, amount=money(total), count=len(items), period=month_name) if key else texts.t(
        "operations.create_salary_payment.brief", amount=money(total), count=len(items), period=month_name)  # fmt: skip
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

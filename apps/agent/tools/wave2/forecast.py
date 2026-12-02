"""Операция 3: прогноз остатка (READ). Считает код в Decimal из данных банка: доступно сейчас + ожидаемые
поступления − обязательные платежи по календарю − входящие счета − платежи по расписанию − платежи по кредиту −
документы, которые ждут подписи, − привычные траты. Назвал человек зарплату — и она, по прошлой выплате. Модель ничего
не считает (Р-40); слагаемые, которые видит человек, сходятся с итогом (круг проверяющих 3, А17)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from pydantic import Field

from apps.agent import texts
from apps.agent.core import topup
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    NEW_YEAR_RE,
    Z,
    money,
    named_target,
    pick_account,
    set_view,
    sum_money,
    target_date,
    wlabel,
    wt,
)
from apps.common.agent_response import Assumption
from apps.common.bank import BankError, DocStatus, Document
from apps.common.money import Currency, format_date, q
from apps.common.operations import RiskClass

FORECAST_MAX_DAYS = 366  # дальше года прогноз не считаем
SHORT_TAIL = 4  # до конца месяца меньше стольких дней, а срок не назван — считаем на месяц вперёд


class ForecastBalanceInput(OpInput):
    until: date | None = Field(default=None, description="На какую дату прогноз, если названа точно")
    period: str | None = Field(default=None, description="Словами человека: «до конца месяца», «до пятницы»")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")


def _schedule_dates(next_date: date | None, kind: str, until: date) -> list[date]:
    out: list[date] = []
    when = next_date
    while when is not None and when <= until and len(out) < 12:
        out.append(when)
        if kind != "monthly":
            break
        month = when.month % 12 + 1
        year = when.year + (when.month == 12)
        when = date(year, month, min(when.day, 28))
    return out


SPEND_RE = re.compile(
    r"(?:сколько|скока|кольки)\s+(?:\S+\s+){0,4}?(?:потрачу|истрачу|уйдет|уходит|потратится|придется|спишут|выйдет|патрачу|пойдзе)"
)
ENOUGH_RE = re.compile(r"(?<![а-я])(?:хватит|хватает|хопиць|дотяну|протяну|уложусь|не\s+уйду|дотянуть|достаточно)")
HABIT = frozenset({"other", "rent", "bank_fee"})  # налоги, зарплата и поставщики — из календаря и счетов


async def _habit(ctx: OpContext, account_id: str, planned: set, days: int) -> tuple[Decimal, str | None]:
    """Привычные траты на `days` дней вперёд: среднее за три полных месяца по покупкам, аренде и комиссиям. Что стоит на
    автоплатеже, уже учтено расписанием."""
    month = ctx.today.replace(day=1)
    start = month
    for _ in range(3):
        start = (start - timedelta(days=1)).replace(day=1)
    last = month - timedelta(days=1)
    rows, ev = await ctx.gw.tracked("list_transactions", account_id, start, last, direction="debit", limit=1000)
    total = sum_money(t.amount for t in rows if (t.category or "other") in HABIT and t.counterparty_id not in planned)
    return q(total * days / max((month - start).days, 1)), ev


SALARY_RE = re.compile(
    r"(?<![а-я])(?:зарплат\w*|зарплац\w*|заработн\w+\s+плат\w*|заработк\w*|заробк\w*|зп(?![а-я])"
    r"|выплат\w*\s+(?:сотрудник|работник|людям|персонал)\w*)"
)
TAX_RE = re.compile(r"(?<![а-я])(?:налог|податк|падатк|взнос|фсзн|подоходн|имнс)")
LOAN_RE = re.compile(r"(?<![а-я])(?:кредит|крэдыт|заем|займ)")
# Уходят со счёта, как только человек подпишет: в прогнозе — отдельной строкой «ждут подписи».
WAITS = (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE)
OUT_TYPES = frozenset({"payment_order", "budget_payment", "payment_batch", "salary", "own_transfer", "loan_repayment",
                       "deposit_order", "fx_order"})  # fmt: skip
PREPOSITIONAL = ("январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре", "октябре",
                 "ноябре", "декабре")  # fmt: skip


@dataclass(frozen=True)
class Salary:
    """Зарплата в прогнозе: сколько и по какой прошлой выплате."""

    amount: Decimal
    like: date
    event: str | None


async def _salary(ctx: OpContext, account_id: str, until: date) -> Salary | None:
    """Зарплата по прошлой выплате: столько раз, сколько её день выпадает до даты (хотя бы раз — о ней спросили)."""
    from apps.agent.tools.wave2.salary import _paid

    paid, waiting = await _paid(ctx, account_id)
    if not paid or waiting:
        return None  # черновик выплаты уже ждёт подписи: он посчитан своей строкой
    day, amount = max(paid.values())
    times, month = 0, day
    while times < 12:
        year, number = (month.year + 1, 1) if month.month == 12 else (month.year, month.month + 1)
        month = date(year, number, min(day.day, 28))
        if month > until:
            break
        times += month >= ctx.today
    return Salary(q(amount * max(times, 1)), day, ctx.gw.last_event_id)


async def _loan(ctx: OpContext, account_id: str, until: date) -> tuple[Decimal, str | None]:
    """Платежи по кредитам с этого счёта по графику банка до даты. Кредитов в банке нет — ноль."""
    try:
        loans, ev = await ctx.gw.tracked("list_loans")
    except (BankError, AttributeError):
        return Z, None
    due = Z
    for loan in loans:
        if loan.status != "active" or loan.account_id != account_id:
            continue
        rows = [p for p in loan.schedule if not p.paid] or ([loan.next_payment] if loan.next_payment else [])
        due += sum_money(p.payment for p in rows if p.due <= until)
    return q(due), ev


async def waiting_documents(ctx: OpContext, account_id: str) -> tuple[list[Document], str | None]:
    """Документы этого счёта, которые ждут подписи: деньги ещё здесь, но уже обещаны."""
    try:
        docs, ev = await ctx.gw.tracked("list_documents", limit=100)
    except BankError:
        return [], None

    def mine(d: Document) -> bool:
        source = d.fields.from_account_id if d.fields is not None else d.payer.account_id if d.payer else account_id
        money_out = d.type in OUT_TYPES and d.amount is not None and d.currency == Currency.BYN
        return money_out and d.status in WAITS and source == account_id

    return [d for d in docs if mine(d)], ev


def linked_to(docs: list[Document], field: str) -> set[str]:
    """Счета и налоги, за которые документ уже подготовлен: второй раз в расчёт они не идут."""
    out = {str(getattr(d.fields, field)) for d in docs if d.fields is not None and getattr(d.fields, field)}
    for d in docs:
        rows = [d.details or {}, *((d.details or {}).get("items") or [])]
        out |= {str(x[field]) for x in rows if isinstance(x, dict) and x.get(field)}
    return out


@dataclass(frozen=True)
class Outlook:
    """Что придёт и что уйдёт со счёта до даты: одни и те же числа у прогноза и у «хватает ли на платёж по кредиту»."""

    available: Decimal
    income: Decimal
    acquiring: Decimal
    per_day: Decimal
    duties: Decimal
    to_pay: Decimal
    planned: Decimal
    habit: Decimal
    events: dict[str, str | None]
    loan: Decimal = Z
    salary: Salary | None = None
    waiting: tuple[Document, ...] = ()

    @property
    def pending(self) -> Decimal:
        return sum_money(d.total_debit or d.amount or Z for d in self.waiting)

    @property
    def wages(self) -> Decimal:
        return self.salary.amount if self.salary else Z

    @property
    def outgo(self) -> Decimal:
        return q(self.duties + self.to_pay + self.planned + self.habit + self.loan + self.wages + self.pending)

    @property
    def balance(self) -> Decimal:
        return q(self.available + self.income + self.acquiring - self.outgo)


WINDOW = 14  # по скольким дням эквайринга считаем поступления


async def outlook(ctx: OpContext, account_id: str, until: date, *, spend: bool = False, loans: bool = False,
                  salary: bool = False) -> Outlook:  # fmt: skip
    """`spend` — спросили о тратах; привычные траты учитываются и на срок от двадцати дней. `loans` — вместе с платежами
    по кредиту (о самом кредите спрашивают без них: его платёж вычитают отдельно), `salary` — назвали зарплату."""
    bal, ev_bal = await ctx.gw.tracked("get_balance", account_id)
    outgoing, ev_out = await ctx.gw.tracked("list_invoices", "outgoing", status="unpaid")
    incoming, ev_in = await ctx.gw.tracked("list_invoices", "incoming", status="unpaid")
    obligations, ev_obl = await ctx.gw.tracked("list_obligations", ctx.today, until)
    schedules, ev_sch = await ctx.gw.tracked("list_schedules", status="active")
    acq, ev_acq = await ctx.gw.tracked("get_acquiring_summary", ctx.today - timedelta(days=WINDOW), ctx.today)
    per_day = q(acq.net_total / WINDOW)
    waiting, ev_wait = await waiting_documents(ctx, account_id)
    bills, taxes = linked_to(waiting, "invoice_id"), linked_to(waiting, "obligation_id")
    loan, ev_loan = await _loan(ctx, account_id, until) if loans else (Z, None)
    wages = await _salary(ctx, account_id, until) if salary else None
    days = max((until - ctx.today).days, 0)
    habit, ev_hab = Z, None
    if spend or days >= 20:
        habit, ev_hab = await _habit(ctx, account_id, {s.counterparty_id for s in schedules}, days)
    return Outlook(
        available=bal.available,
        income=sum_money(i.amount - i.paid_amount for i in outgoing if ctx.today <= i.due_date <= until),
        acquiring=q(per_day * days),
        per_day=per_day,
        duties=sum_money(o.amount for o in obligations
                         if o.status != "paid" and o.due_date <= until and o.id not in taxes),
        to_pay=sum_money(i.amount - i.paid_amount for i in incoming if i.due_date <= until and i.id not in bills),
        planned=sum_money(s.amount for s in schedules if s.from_account_id == account_id
                          for _ in _schedule_dates(s.next_date, s.rule.kind, until)),
        habit=habit,
        loan=loan,
        salary=wages,
        waiting=tuple(waiting),
        events={"bal": ev_bal, "out": ev_out, "in": ev_in, "obl": ev_obl, "sch": ev_sch, "acq": ev_acq, "hab": ev_hab,
                "loan": ev_loan, "wait": ev_wait},
    )  # fmt: skip


def _parts(ctx: OpContext, look: Outlook) -> dict[str, str]:
    """Что уйдёт, по частям: те же слагаемые, из которых считан итог. Нулевых не показываем."""
    salary = look.salary
    like = PREPOSITIONAL[salary.like.month - 1] if salary else ""
    numbers = ", ".join(f"№ {d.number}" for d in look.waiting[:3])
    waiting = "waiting" if len(look.waiting) <= 3 else "waiting_many"
    rows = [
        ("duties", look.duties, {}),
        ("to_pay", look.to_pay, {}),
        ("planned", look.planned, {}),
        ("loan", look.loan, {}),
        ("salary", look.wages, {"month": like}),
        (waiting, look.pending, {"numbers": numbers}),
        ("habit", look.habit, {}),
    ]
    for d in look.waiting[:3]:
        ctx.facts.text(texts.label("doc_number"), d.number, step=ctx.step_id, event=look.events["wait"])
    return {key: wt(f"forecast.part_{key}", amount=money(amount), **values) for key, amount, values in rows if amount}


SAID_TERM_RE = re.compile(
    r"(?<![а-яa-z])(?:до|к|ко|на|в|во|за|у|по|каля|праз|через)\s+(?:конц\w+\s+|начал\w+\s+|середин\w+\s+)?(?:\S+\s+)?"
    r"(?:январ|феврал|март|апрел|ма[йея]|июн|июл|август|сентябр|октябр|ноябр|декабр|студзен|лют|сакавик|красавик|травен|"
    r"чэрвен|липен|жнивен|верас|кастрычник|листапад|снежан|снежн|месяц|недел|тыдн|пятниц|год|квартал|конц)\w*"
    r"|через\s+\d{1,3}\s+д\w+|до\s+нового\s+года|\d{1,2}\.\d{1,2}(?:\.\d{4})?"
    r"|(?<![а-я])(?:сегодня|завтра|послезавтра|сення|заутра|на\s+выходных|полгода)(?![а-я])"
    r"|(?<![а-я])(?:до|к|ко|на|в|во|у|да)\s+(?:понедельник|вторник|сред[уеы]|четверг|суббот|воскресен)\w*"
)


def _month_last(today: date) -> date:
    return (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


WEEKDAYS = ("понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресен")
AHEAD = {"сегодня": 0, "сення": 0, "завтра": 1, "заутра": 1, "послезавтра": 2}
DATE_RE = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?![\d.]*\d)")
DAYS_RE = re.compile(r"(?<![а-я])(?:через|праз)\s+(?:(\d{1,3})\s+)?(дн|день|недел|тыдн|тыдзен|месяц)\w*")
DAY_OF_RE = re.compile(
    r"(?<![\d.,])(\d{1,2})(?:-?го)?\s+(январ|феврал|март|апрел|ма[йея]|июн|июл|август|сентябр|октябр|ноябр|декабр|студзен|лютага|сакавик|"
    r"красавик|траун|чэрвен|липен|жнив|верас|кастрычник|листапад|снежн)\w*"
)
MONTH_OF = (
    "январ студзен", "феврал лютага", "март сакавик", "апрел красавик", "май мая мае траун", "июн чэрвен",
    "июл липен", "август жнив", "сентябр верас", "октябр кастрычник", "ноябр листапад", "декабр снежн",
)  # fmt: skip


def _day(year: int, month: int, day: int, today: date, fixed: bool) -> date | None:
    try:
        when = date(year, month, day)
        return when if fixed or when >= today else date(year + 1, month, day)
    except ValueError:
        return None


def said_until(message: str | None, today: date) -> date | None:
    """Дата «до когда», которую назвал сам человек: «на 10.12.2026», «к 15 декабря», «до пятницы», «через две недели».
    Не назвал или назвал непонятно — None: тогда срок передаёт модель."""
    low = (message or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    if NEW_YEAR_RE.search(low):
        return date(today.year, 12, 31)
    if m := DATE_RE.search(low):
        year = int(m.group(3) or today.year)
        return _day(year, int(m.group(2)), int(m.group(1)), today, bool(m.group(3)))
    if m := DAY_OF_RE.search(low):
        month = next(i for i, stems in enumerate(MONTH_OF, start=1) if m.group(2) in stems.split())
        return _day(today.year, month, int(m.group(1)), today, False)
    if m := DAYS_RE.search(low):
        step = {"д": 1, "н": 7, "т": 7, "м": 30}[m.group(2)[0]]
        return today + timedelta(days=int(m.group(1) or 1) * step)
    for word, days in AHEAD.items():
        if re.search(rf"(?<![а-я]){word}(?![а-я])", low):
            return today + timedelta(days=days)
    for i, stem in enumerate(WEEKDAYS):
        if re.search(rf"(?<![а-я])(?:до|к|ко|на|в|во|у|да)\s+(?:эт\w+\s+|ближайш\w+\s+|следующ\w+\s+)?{stem}\w*", low):
            return today + timedelta(days=(i - today.weekday()) % 7)
    if re.search(r"конц\w+\s+(?:эт\w+\s+)?недел|выходн", low):
        return today + timedelta(days=(4 - today.weekday()) % 7)
    return None


def _said_term(ctx: OpContext) -> str | None:
    """Срок словами самого человека. Не назвал — None: за него срок не придумываем и не цитируем."""
    low = (ctx.session.message or "").lower().replace("ё", "е").replace("ў", "у")
    if NEW_YEAR_RE.search(low):
        return wt("phrases.until_new_year")
    m = SAID_TERM_RE.search(low.replace("і", "и"))
    return m.group(0).strip() if m else None


async def forecast_balance(ctx: OpContext, args: ForecastBalanceInput) -> OpResult:
    result = OpResult(summary_key="answer")
    said = (ctx.session.message or "").lower().replace("ё", "е").replace("і", "и")
    own = said_until(ctx.session.message, ctx.today) or named_target(ctx.session.message, ctx.today)
    until = own or target_date(args.period, args.until, ctx.today)  # «до Нового года» — словами человека, а не модели
    term = _said_term(ctx) if ctx.session.message else args.period
    key = "forecast_default" if until == _month_last(ctx.today) else "forecast_default_date"
    if not term and key == "forecast_default" and (until - ctx.today).days < SHORT_TAIL:
        # 30-го «до конца месяца» — это прогноз на сегодня, с нулями: срок не назван — считаем на месяц вперёд
        until, key = ctx.today + timedelta(days=30), "forecast_default_month"
    horizon = ctx.today + timedelta(days=FORECAST_MAX_DAYS)
    if until > horizon:
        # дальше года прогноз по двум неделям эквайринга — выдумка: считаем на год и говорим об этом прямо
        until = horizon
        result.assumptions.append(
            Assumption(kind="period", text=wt("assumptions_extra.forecast_cap", date=format_date(horizon)))
        )
    if until < ctx.today:
        until = ctx.today
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "forecast_balance")
    if isinstance(acc, OpResult):
        return acc
    step = ctx.step_id
    # «сколько я потрачу», «хватит ли до Нового года» — привычные траты тоже в счёт: в среднем за три полных месяца
    named = bool(SALARY_RE.search(said))
    look = await outlook(ctx, acc.id, until, spend=bool(SPEND_RE.search(said)), loans=True, salary=named)
    income, acquiring, per_day, window = look.income, look.acquiring, look.per_day, WINDOW
    duties, to_pay, planned = look.duties, look.to_pay, look.planned
    ev_bal, ev_out, ev_in = look.events["bal"], look.events["out"], look.events["in"]
    ev_obl, ev_sch, ev_acq = look.events["obl"], look.events["sch"], look.events["acq"]
    days_ahead = max((until - ctx.today).days, 0)
    forecast, habit, ev_hab = look.balance, look.habit, look.events["hab"]

    f_av = ctx.facts.money(texts.label("available_on", account=acc.title), look.available, step=step, event=ev_bal)
    f_inc = ctx.facts.money(wlabel("expected_income"), income, step=step, event=ev_out)
    f_obl = ctx.facts.money(wlabel("expected_obligations"), duties, step=step, event=ev_obl)
    f_inv = ctx.facts.money(wlabel("expected_invoices"), to_pay, step=step, event=ev_in)
    f_sch = ctx.facts.money(wlabel("expected_schedules"), planned, step=step, event=ev_sch)
    f_date = ctx.facts.date(wlabel("forecast_date"), until, step=step, event=None, source="calc")
    f_per = ctx.facts.money(wlabel("acquiring_per_day"), per_day, step=step, event=ev_acq, source="calc")
    f_acq = ctx.facts.money(wlabel("expected_acquiring"), acquiring, step=step, event=ev_acq, source="calc",
                            derived_from=[f_per.id], formula=f"{f_per.id} × {days_ahead}")  # fmt: skip
    parts = [f_av.id, f_inc.id, f_acq.id, f_obl.id, f_inv.id, f_sch.id]
    formula = f"{f_av.id} + {f_inc.id} + {f_acq.id} − {f_obl.id} − {f_inv.id} − {f_sch.id}"
    more = (
        ("expected_loan", look.loan, look.events["loan"], "bank"),
        ("expected_salary", look.wages, look.salary.event if look.salary else None, "calc"),
        ("expected_waiting", look.pending, look.events["wait"], "calc"),
        ("expected_habit", habit, ev_hab, "calc"),
    )
    for label, value, ev, source in more:
        if value:
            f = ctx.facts.money(wlabel(label), value, step=step, event=ev, source=source)
            parts, formula = [*parts, f.id], f"{formula} − {f.id}"
    # пополнение, которое назвал человек («если пополнение будет в 5000 бун»): приходит на счёт (запись 02.12 08:15, п. 4)
    top = topup.said(ctx.session.message)
    if top:
        f_top = ctx.facts.money(wlabel("expected_topup"), top, step=step, event=None, source="user")
        parts, formula, forecast = [*parts, f_top.id], f"{formula} + {f_top.id}", forecast + top
    f_res = ctx.facts.money(wlabel("forecast_balance"), forecast, step=step, event=None, source="calc",
                            derived_from=parts, formula=formula)  # fmt: skip
    result.fact_ids += [f_res.id, f_date.id, *parts, f_per.id]
    set_view(ctx, result, f_res.id, parts, f_res.id, (ctx.today, until))
    if term:
        period_text = texts.t("assumptions.period", phrase=term, date_from=format_date(ctx.today),
                              date_to=format_date(until))  # fmt: skip
    else:
        period_text = wt(f"assumptions_extra.{key}", date=format_date(until))
    result.assumptions.append(Assumption(kind="period", text=period_text))
    coming, going = q(income + acquiring), look.outgo
    ctx.facts.money(wlabel("expected_in"), coming, step=step, event=None, source="calc",
                    derived_from=[f_inc.id, f_acq.id], formula=f"{f_inc.id} + {f_acq.id}")  # fmt: skip
    ctx.facts.money(wlabel("expected_spend"), going, step=step, event=None, source="calc")
    parts_said = _parts(ctx, look)
    values = {"available": money(look.available), "date": format_date(until), "income": money(coming),
              "total": money(going), "parts": ", ".join(parts_said.values())}  # fmt: skip
    result.summary_lines.append(wt("steps.forecast_sum" if parts_said else "steps.forecast_sum_none", **values))
    if acquiring:
        result.summary_lines.append(wt("steps.forecast_acquiring", days=window, per_day=money(per_day)))
    if forecast < Z:
        short = money(-forecast)
        result.summary_lines.append(wt("steps.forecast_negative", date=format_date(until), shortfall=short))
    result.brief = texts.t("operations.forecast_balance.brief", date=format_date(until), amount=money(forecast))
    result.summary_lines.insert(0, result.brief)
    # что человек назвал сам, — сразу под ответом: он спросил «на зарплату и налоги», а не «вообще»
    asked = [parts_said[key] for key, mark in (("salary", SALARY_RE), ("duties", TAX_RE), ("loan", LOAN_RE))
             if mark.search(said) and key in parts_said]  # fmt: skip
    if asked:
        result.summary_lines.insert(1, wt("steps.forecast_asked", parts=", ".join(asked)))
    if named and look.salary is None and not any(d.type == "salary" for d in look.waiting):
        result.summary_lines.insert(1, wt("steps.forecast_no_salary"))
    if SPEND_RE.search(said):
        result.summary_lines.insert(1, wt("steps.forecast_spend_sum", date=format_date(until), total=money(going)))
    if top and (ENOUGH_RE.search(said) or forecast < Z):
        # «С пополнением 5 000,00 BYN к 31.12.2026 не хватит 1 751,69 BYN» — названная сумма видна в самом ответе
        key = "steps.forecast_topup_ok" if forecast >= Z else "steps.forecast_topup_short"
        result.summary_lines[0] = wt(key, topup=money(top), date=format_date(until), amount=money(forecast),
                                     shortfall=money(-forecast))  # fmt: skip
        result.brief = result.summary_lines[0]
    elif ENOUGH_RE.search(said):
        # первая строка — ответ на вопрос «хватит ли»
        if forecast >= Z:
            result.summary_lines[0] = wt("steps.forecast_ok", date=format_date(until), amount=money(forecast))
        else:
            short = money(-forecast)
            result.summary_lines[0] = wt("steps.forecast_short", date=format_date(until), shortfall=short)
        result.brief = result.summary_lines[0]
    result.data_for_model = {"date": until.isoformat(), "forecast": f"{forecast:.2f}",
                             "available": f"{look.available:.2f}", "expected_income": f"{income:.2f}",
                             "obligations": f"{duties:.2f}", "invoices_to_pay": f"{to_pay:.2f}",
                             "scheduled": f"{planned:.2f}", "loan": f"{look.loan:.2f}",
                             "salary": f"{look.wages:.2f}", "awaiting_signature": f"{look.pending:.2f}",
                             "usual_spending": f"{habit:.2f}"}  # fmt: skip
    return result


OPERATION = Operation(
    name="forecast_balance",
    catalog_no=3,
    risk=RiskClass.READ,
    input_model=ForecastBalanceInput,
    handler=forecast_balance,
    description_for_model=(
        "Прогноз остатка на дату: сколько останется после ожидаемых поступлений по выставленным счетам, "
        "обязательных платежей, входящих счетов и платежей по расписанию. Считает код по данным банка. "
        "Вызывай на «хватит ли денег до конца месяца», «сколько останется к пятнице»."
    ),
    section="accounts",
    wave=2,
    example="Хватит ли денег до конца месяца?",
)

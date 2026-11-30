"""Операция 33: напоминания (DRAFT, подтверждается кнопкой). Документ `assistant_reminder`: хранит банк.

Два вида: «напомни про обязательный платёж за N дней до срока» — срок и сумму даёт календарь банка, помощник их
не вычисляет; и «напомни такого-то числа о том-то» — дата и текст только из слов человека. Чего не сказано —
помощник спрашивает. Показать действующие напоминания — тем же вызовом с `action="list"`.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import BY_MONTH_STEMS, MONTH_STEMS
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    bad_input,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    money,
    not_found,
    wlabel,
)
from apps.common.bank import BankError, DocStatus, DocumentDraftInput
from apps.common.bank_wave2 import validate_details
from apps.common.money import format_date
from apps.common.operations import RiskClass

DEFAULT_DAYS_BEFORE = 3
OBLIGATION_HORIZON_DAYS = 120
MAX_LINES = 8


class ReminderInput(OpInput):
    action: Literal["create", "list"] = Field(default="create", description="create — поставить, list — показать")
    text: str | None = Field(default=None, max_length=200, description="О чём напомнить — словами человека")
    when: str | None = Field(
        default=None, max_length=80, description="Когда напомнить — словами человека: «завтра», «5 декабря»"
    )
    remind_on: date | None = Field(default=None, description="Дата напоминания, если названа точно")
    obligation: Literal["tax", "fszn", "any"] | None = Field(
        default=None, description="Напомнить про обязательный платёж из календаря: налог, взносы или ближайший"
    )
    days_before: int | None = Field(default=None, ge=0, le=60, description="За сколько дней до срока платежа")


WEEKDAY_STEMS = (
    "(?:понедельник|панядзел)", "(?:вторник|ауторак|ауторк)", "(?:сред[уеы]|серад)", "(?:четверг|чацвер)", "(?:пятниц|пятниц)", "(?:суббот|субот)",
    "(?:воскресень|нядзел(?!ю\\s+назад))",
)  # fmt: skip
AFTER_WORDS = {
    "один": 1, "одну": 1, "адзин": 1, "пару": 2, "два": 2, "две": 2, "дзве": 2, "три": 3, "тры": 3, "четыре": 4, "чатыры": 4, "пять": 5, "пяць": 5,
    "шесть": 6, "шэсць": 6, "семь": 7, "сем": 7, "восемь": 8, "восем": 8, "девять": 9, "дзевяць": 9, "десять": 10, "дзесяць": 10, "четырнадцать": 14,
    "пятнадцать": 15, "двадцать": 20, "тридцать": 30,
}  # fmt: skip
AFTER_RE = re.compile(
    r"(?:через|праз)\s+(?:(?P<n>\d{1,3}|" + "|".join(AFTER_WORDS) + r")\s+)?(?P<u>дн\w*|ден\w*|дзен\w*|недел\w*|тыдз\w*|тыдн\w*|месяц\w*)"
    r"|(?P<u2>дня|дней|недел\w*|месяц\w*)\s+(?:через|праз)\s+(?P<n2>\d{1,3}|" + "|".join(AFTER_WORDS) + r")(?![а-я])"
)


def parse_when(phrase: str | None, today: date) -> date | None:
    """Дата из слов человека: «завтра», «послезавтра», «через 5 дней», «05.12.2026», «5 декабря». Нет даты — None."""
    low = (phrase or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")
    m = re.search(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", low)
    if m:
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            when = date(year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        return when if m.group(3) or when >= today else date(year + 1, when.month, when.day)
    if "послезавтра" in low or "паслязаутра" in low:
        return today + timedelta(days=2)
    if "завтра" in low or "заутра" in low:
        return today + timedelta(days=1)
    # «через 3 дня», «через три дня», «дня через три», «через пару недель», «праз тыдзень», «через месяц»
    m = AFTER_RE.search(low)
    if m:
        raw = m.group("n") or m.group("n2") or ""
        n = int(raw) if raw.isdigit() else AFTER_WORDS.get(raw, 1)
        unit = m.group("u") or m.group("u2")
        if unit.startswith(("мес", "месяц")):
            month = today.month - 1 + n
            year, month = today.year + month // 12, month % 12 + 1
            return date(year, month, min(today.day, 28 if month == 2 else 30 if month in (4, 6, 9, 11) else 31))
        return today + timedelta(days=n * (7 if unit.startswith(("нед", "тыд")) else 1))
    # «в пятницу», «в понедельник», «во вторник» — ближайший такой день после сегодняшнего (сегодня — через неделю)
    for i, stem in enumerate(WEEKDAY_STEMS):
        if re.search(r"\b(в|во|на|к|до)\s+" + stem, low) or re.search(r"\b" + stem + r"\w*\b", low):
            ahead = (i - today.weekday()) % 7 or 7
            return today + timedelta(days=ahead)
    for i, stem in enumerate(MONTH_STEMS, start=1):
        m = re.search(r"(\d{1,2})\s*(?:-?го\s+)?" + stem + r"[а-я]*", low)
        if m and (stem != "ма" or re.search(r"\d{1,2}\s*(?:-?го\s+)?ма[яй]\b", low)):
            try:
                when = date(today.year, i, int(m.group(1)))
            except ValueError:
                return None
            return when if when >= today else date(today.year + 1, i, when.day)
    for i, stem in enumerate(BY_MONTH_STEMS, start=1):
        m = re.search(r"(\d{1,2})\s*(?:-?(?:га|го)\s+)?" + stem + r"[а-я]*", low)
        if m and 1 <= int(m.group(1)) <= 28:  # «на 5 снежня»
            when = date(today.year, i, int(m.group(1)))
            return when if when >= today else date(today.year + 1, i, when.day)
    m = DAY_ONLY_RE.search(low)
    if m and 1 <= int(m.group(1)) <= 28:
        # «25-го», «5 числа» — ближайшее такое число после сегодняшнего
        day = int(m.group(1))
        month = today.month if day > today.day else today.month % 12 + 1
        return date(today.year + (1 if month < today.month else 0), month, day)
    return None


DAY_ONLY_RE = re.compile(
    r"(?<![\d.,])(\d{1,2})(?:\s*-?\s*(?:го|ого|му|ому|га)|\s+числа)(?![а-я])(?!\s+(?:" + "|".join(MONTH_STEMS) + r"))"
)
REMIND_PART_RE = re.compile(r"напомн|нагада|напамин|напамін|не\s+забы|дай\s+знать|напоминани|маякн|пни\s+меня")
BEFORE_DUE_RE = re.compile(r"(?<![а-я])за\s+(?:\S+\s+){0,2}?(?:дн\w*|день|дзень|дзен\w*|недел\w*|тыдз\w*|сутки)")


def own_day(message: str | None, today: date) -> date | None:
    """День, который человек назвал для самого напоминания: «напомните завтра про взносы», «25-го напомни про налог».
    «За три дня до срока», «налог до 7 декабря» — это о сроке, а не о дне напоминания."""
    low = (message or "").lower().replace("ё", "е")
    for part in (p for p in re.split(r"[.!?;,\n]+", low) if REMIND_PART_RE.search(p)):
        if BEFORE_DUE_RE.search(part):
            continue
        clean = re.sub(r"(?<![а-я])(?:до|срок\w*)\s+(?:\S+\s+){0,1}?\d{1,2}\S*(?:\s+[а-я]+)?", " ", part)
        if (when := parse_when(clean, today)) is not None and when >= today:
            return when
    return None


async def active_reminders(ctx: OpContext) -> tuple[list, str | None]:
    docs, ev = await ctx.gw.tracked("list_documents_by_type", "assistant_reminder", status=DocStatus.EXECUTED)
    rows = [d for d in docs if d.details.get("action", "create") == "create" and d.details.get("active", True)]
    return [d for d in rows if not d.details.get("deleted_at")], ev


async def _list(ctx: OpContext) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    rows, ev = await active_reminders(ctx)
    f_count = ctx.facts.count(wlabel("reminders_count"), len(rows), step=ctx.step_id, event=ev)
    result.fact_ids.append(f_count.id)
    if not rows:
        result.summary_lines = [texts.t("reminders.empty")]
    else:
        result.summary_lines = [texts.t("reminders.title") + ":"]
        for doc in rows[:MAX_LINES]:
            d = doc.details
            when = d.get("remind_on")
            if when:
                f_when = ctx.facts.date(wlabel("reminder_date"), date.fromisoformat(when), step=ctx.step_id, event=ev)
                result.fact_ids.append(f_when.id)
                result.summary_lines.append(texts.t("reminders.created", date=f_when.value, text=d.get("text") or ""))
            else:
                result.summary_lines.append(texts.t("reminders.due", text=d.get("text") or ""))
    result.brief = result.summary_lines[0]
    result.data_for_model = {"count": len(rows)}
    return result


async def create_reminder(ctx: OpContext, args: ReminderInput) -> OpResult:
    if args.action == "list":
        return await _list(ctx)
    result = OpResult()
    step = ctx.step_id
    today = ctx.today
    details: dict = {"action": "create"}
    named_day = own_day(ctx.session.message, today)
    if args.obligation:
        obligations, ev = await ctx.gw.tracked(
            "list_obligations", today, today + timedelta(days=OBLIGATION_HORIZON_DAYS)
        )
        upcoming = sorted(
            (o for o in obligations if o.status != "paid" and args.obligation in ("any", o.kind)),
            key=lambda o: (o.due_date, o.id),
        )
        if not upcoming:
            return not_found("obligation")
        target = upcoming[0]
        days = DEFAULT_DAYS_BEFORE if args.days_before is None else args.days_before
        when = max(target.due_date - timedelta(days=days), today)
        if named_day is not None:
            when = named_day  # «про взносы напомните завтра»: день назвал человек — от срока его не отсчитываем
            details.update(text=target.title[:200], remind_on=when.isoformat())
        else:
            details.update(obligation_id=target.id, days_before=days, text=target.title[:200])
        # срок и сумма — из календаря банка: помощник их не вычисляет
        f_amount = ctx.facts.money(target.title, target.amount, target.currency, step=step, event=ev)
        f_due = ctx.facts.date(texts.label("due_date"), target.due_date, step=step, event=ev)
        result.fact_ids += [f_amount.id, f_due.id]
        result.summary_lines.append(
            texts.t(
                "reminders.about_obligation",
                amount=money(target.amount, target.currency),
                due_date=format_date(target.due_date),
            )
        )
        reminder = target.title
    else:
        text = (ctx.session.resolved.get("text") or args.text or "").strip()
        # дата — из аргумента модели или из слов человека этого хода (модель могла не передать «в пятницу»)
        when_raw = args.remind_on or parse_when(args.when, today) or parse_when(ctx.session.message, today)
        if not text:
            return clarify("other", "reminder_text", [], "create_reminder")
        if when_raw is None:
            return clarify("other", "reminder_date", [], "create_reminder")
        if when_raw < today:
            return bad_input("details.remind_on", "date_out_of_range")
        when = when_raw
        reminder = ctx.labeler.unmask_text(text)[:200]
        details.update(text=reminder, remind_on=when.isoformat())
    f_when = ctx.facts.date(wlabel("reminder_date"), when, step=step, event=None, source="calc")
    result.fact_ids.append(f_when.id)
    details = validate_details("assistant_reminder", details)
    try:
        doc = await create_document_once(
            ctx, "create_reminder", DocumentDraftInput(type="assistant_reminder", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    result.summary_lines.insert(0, texts.t("reminders.created", date=format_date(when), text=reminder))
    brief = texts.t("operations.create_reminder.brief", reminder=reminder, date=format_date(when))
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_reminder",
    catalog_no=33,
    risk=RiskClass.DRAFT,
    input_model=ReminderInput,
    handler=create_reminder,
    description_for_model=(
        "Напоминание. Про обязательный платёж: obligation=tax (налог), fszn (взносы) или any и days_before — за "
        "сколько дней до срока; срок и сумму даёт календарь банка. Про своё дело: text — о чём, when — когда, "
        "словами человека. Подтверждается кнопкой. action=list — показать действующие напоминания. «Напомни за три "
        "дня до налога», «Напомни завтра позвонить бухгалтеру»."
    ),
    section="service",
    wave=3,
    example="Напомни за три дня до налога",
    intent=r"напомни(?!л)|напомнить|нагадай|пни\s+меня|напоминани|напамина",
)

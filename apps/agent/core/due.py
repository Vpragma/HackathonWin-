"""Вопрос о сроке — не поручение (переписка тестировщиков 01.12, П3): «до какого числа нужно оплатить счёт ЛакКраски»,
«что нужно оплатить 06 числа». Отвечает чтение счетов; документ готовится только по кнопке «Подготовить платёж»."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core import payees
from apps.agent.llm.base import ToolCall
from apps.common.agent_response import Option
from apps.common.bank import BankError

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

A, Z = r"(?<![а-я])", r"(?![а-я])"
WHEN_RE = re.compile(
    A + r"(?:до\s+какого\s+(?:числа|срока|дня)|к\s+какому\s+(?:числу|сроку)|какой\s+(?:крайний\s+)?срок|когда\s+(?:крайний\s+срок|последний\s+день|(?:мне\s+)?(?:нужно|надо|пора)))\s+(?:\S+\s+){0,4}?(?:оплат\w*|заплат\w*|платить|уплат\w*|сч[её]т\w*|плат[её]ж\w*)"
)
WHAT_RE = re.compile(
    A + r"(?:что|какие\s+сч\w+|кому|какой\s+сч[её]т|что\s+именно)\s+(?:\S+\s+){0,3}?(?:нужно|надо|должен|должна|предстоит|пора)\s+(?:\S+\s+){0,2}?(?:оплат\w*|заплат\w*|платить|уплат\w*)"
)
FILL_RE = re.compile(A + r"(?:по|за|для|сч[её]т[а-я]*|плат[её]ж[а-я]*|оплат[а-я]*|заплат[а-я]*|нужно|надо|мне|их|его|от|на|ооо|оао|ип|чуп|чтуп|уп)" + Z + r"|[«»\"?!.,]")
MONTHS = ("январ", "феврал", "март", "апрел", "ма[йя]", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
DAY_RE = re.compile(r"(?<![\d.,])(\d{1,2})(?:\s*(?:-?го)?\s*(?:числ\w*|(" + "|".join(MONTHS) + r")[а-я]*)|\.(\d{1,2})(?:\.\d{4})?)(?![\d.])")


def day_of(low: str, today: date) -> date | None:
    """«06 числа», «6 декабря», «06.12» — ближайший такой день, начиная с сегодняшнего."""
    m = DAY_RE.search(low)
    if m is None:
        return None
    day, month = int(m.group(1)), today.month
    if m.group(2):
        month = next(i for i, stem in enumerate(MONTHS, start=1) if re.match(stem, m.group(2)))
    elif m.group(3):
        month = int(m.group(3))
    year = today.year
    for _ in range(13):
        try:
            found = date(year, month, day)
        except ValueError:
            found = None
        if found is not None and found >= today:
            return found
        if m.group(2) or m.group(3):
            year += 1
        else:
            month, year = (1, year + 1) if month == 12 else (month + 1, year)
        if year > today.year + 1:
            return None
    return None


async def route(orch: Orchestrator, run: Run) -> bool:
    """Вопрос о сроке счёта понятен целиком — операцию чтения вызовет код."""
    if run.view.attachment is not None or run.direct is not None or (run.ident.bank or "") == "tz":
        return False
    low = run.message.lower().replace("ё", "е")
    args: dict[str, str] = {}
    if WHEN_RE.search(low):
        try:
            found = payees.distinct(payees.mentions(run.message, await payees.book(run)))
        except BankError:
            found = []
        if not found:
            # справочник целиком банк не отдал: ищем по словам, которые остались без самого вопроса
            words = " ".join(FILL_RE.sub(" ", WHEN_RE.sub(" ", low)).split())
            try:
                found = [m.counterparty for m in await run.gw.search_counterparties(words) if m.score >= 0.85] if len(words) > 2 else []
            except BankError:
                found = []
        if len(found) != 1:
            return False
        args = {"counterparty_query": found[0].name, "answer": "due"}
    elif WHAT_RE.search(low) and (day := day_of(low, orch.clock.today())) is not None:
        args = {"due_on": day.isoformat()}
    if not args:
        return False
    run.allowed_drafts = set()
    run.code_only = True
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="list_incoming_invoices", arguments=args)
    return True


def offer(run: Run, says: list[tuple[str, str]]) -> None:
    """Кнопки «Подготовить платёж» под ответом: нажатие — просьба человека словами."""
    run.session.says = {f"say_{n}": said for n, (_, said) in enumerate(says, start=1)}
    run.extra_options = [Option(id=f"say_{n}", label=label, payload={"action": "say", "text": said}) for n, (label, said) in enumerate(says, start=1)]


def buttons(run: Run) -> None:
    """После ответа о сроке: по найденным счетам — не больше трёх кнопок."""
    if run.resume_call is None or run.resume_call.name != "list_incoming_invoices" or run.error or run.clarification or run.drafts:
        return
    args = run.resume_call.arguments
    if not (args.get("due_on") or args.get("answer")):
        return
    found = [s for s in run.shown if s.kind == "invoice"][:3]
    one = len(found) == 1
    says = []
    for s in found:
        number = s.title.split("№ ", 1)[1].split(" ", 1)[0] if "№ " in s.title else ""
        said = texts.t("due.say", number=number, counterparty=s.counterparty_name)
        says.append((texts.t("due.button") if one else texts.t("due.button_for", counterparty=s.counterparty_name), said))
    if says:
        offer(run, says)

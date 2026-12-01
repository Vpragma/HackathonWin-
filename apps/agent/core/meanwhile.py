"""Посреди вопроса «кому платим?»: встречный вопрос и ответ с новой суммой.

«Погоди, а сколько я им обоим заплатил за осень?» — отвечает код чтением выписки и возвращает тот же вопрос с теми же
вариантами. «Первому, и не пятьсот, а сколько он выставил по счёту» — вариант выбран, сумма — из неоплаченного счёта этого
получателя: один — она и названа, нет или несколько — вопрос о сумме.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import dialog, intent, payees
from apps.agent.core.references import spoken
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.agent.tools.periods import resolve_period
from apps.common.agent_response import Option
from apps.common.bank import BankError
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run
    from apps.agent.core.sessions import PendingClarification

PAY = "create_payment_draft"
# прошедшее время: «сколько я им заплатил», «сколько ушло обоим», «колькі я ім заплаціў»
PAID_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|скольк|скоко|скольки|колько|кольки|сколка|на\s+какую\s+сумму|какую\s+сумму)(?![а-я])(?=.*?(?<![а-я])(?:"
    r"(?:за|о|у|про|вы|пере)?плат(?:ил|ила|или|ив)|(?:за|у|о)плачен\w*|заплаци(?:л|у|ла|ли)|перев(?:ел|ела|ели|одил\w*)|перавев|пераводзи\w*|отправ(?:ил|лял)\w*|"
    r"перечисл(?:ил|ял)\w*|отдал\w*|потратил\w*|ушло|ушла|пошло|скинул\w*|кинул\w*)(?![а-я]))"
)
# «им», «обоим», «каждому» — речь о тех, кого предложили на выбор
THEM_RE = re.compile(
    r"(?<![а-я])(?:им|обоим|обеим|ему|ей|этим|этому|этой|каждому|каждой|всем|тому|той|двоим|троим|яму|ёй|еи|абодвум|кожнаму)(?![а-я])"
)
_ORD = (
    (r"перв\w+|пярш\w+|1(?:-?(?:му|й|ый|ого))?", 0), (r"втор\w+|друг(?:ому|ой|ого|ая)|2(?:-?(?:му|й|ой|ого))?", 1), (r"трет\w+|трэц\w+|3(?:-?(?:му|й|ий|ого))?", 2),
    (r"четв[её]рт\w+|4(?:-?(?:му|й|ый|ого))?", 3), (r"последн\w+|апошн\w+", -1),
)  # fmt: skip
ORD_RE = re.compile("|".join(rf"(?<![\wа-я.,])(?P<o{i}>(?:{rx}))(?![\wа-я]|[.,]\d)" for i, (rx, _) in enumerate(_ORD)))
# «сколько он выставил по счёту», «по счёту», «как в счёте», «столько, сколько в счёте»
BY_INVOICE_RE = re.compile(
    r"(?<![а-я])(?:сколько|скока|столько|сумм\w+)\s+(?:\S+\s+){0,5}?(?:выстав\w*|в\s+счете|по\s+счету|в\s+счет-?фактур\w*)|(?<![а-я])(?:по\s+(?:его\s+|ее\s+|их\s+|этому\s+)?счету|как\s+в\s+счете|из\s+счета|"
    r"сумму\s+(?:по|из|с)\s+сч\w+)(?!\s*(?:№|no|номер|\d))"
)
CITY_RE = re.compile(r"(?<![а-я])(?:что|который|которая|какой|тот|тому|той)?\s*(?:из|в|с)\s+(?P<city>минск\w*|гродн\w*|брест\w*|витебск\w*|гомел\w*|могил[её]в\w*|борисов\w*|лид\w{1,2}|барановичи?\w*|пинск\w*|орш\w{1,2}|солигорск\w*|молодечн\w*)(?![а-я])")
OPEN = ("unpaid", "partially_paid", "overdue")
MOST = 4


def _choices(pending: PendingClarification) -> list[Option]:
    return [o for o in pending.options if o.payload.get("counterparty_id")]


def _places(low: str) -> set[int]:
    return {n for m in ORD_RE.finditer(_without_sums(low)) for i, (_, n) in enumerate(_ORD) if m.group(f"o{i}")}


def _ordinal(text: str, options: list[Option]) -> Option | None:
    """«первому», «2-му», «последнему» — вариант по порядку; названы двое разных — никто."""
    low = spoken(text)
    found = {n for m in ORD_RE.finditer(low) for i, (_, n) in enumerate(_ORD) if m.group(f"o{i}")}
    if len(found) != 1:
        return None
    n = found.pop()
    return options[n] if -len(options) <= n < len(options) else None


async def paid(orch: Orchestrator, run: Run, pending: PendingClarification) -> bool | None:
    """«Погоди, а сколько я им обоим заплатил за осень?» посреди «кому платим?» — сколько и кому, потом тот же вопрос."""
    text = run.raw_message or run.message
    options = _choices(pending)
    if not options or PAID_RE.search(spoken(text)) is None:
        return None
    try:
        named = payees.distinct(payees.mentions(text, await payees.book(run)))
    except BankError:
        named = []
    one = _ordinal(text, options)
    if not named and one is None and THEM_RE.search(spoken(text)) is None:
        return None  # «сколько я потратил на рекламу» — не о тех, из кого выбирают
    ids = [c.id for c in named] or ([str(one.payload["counterparty_id"])] if one else [str(o.payload["counterparty_id"]) for o in options])
    today = orch.clock.today()
    period = resolve_period(text, today)
    start, end = (period.date_from, period.date_to) if period.explicit else (date(today.year, 1, 1), today)
    run.suspended, run.session.pending = pending, None
    run.view.resolved = {"paid_to": ",".join(ids[:MOST])}
    run.allowed_drafts, run.code_only = set(), True
    run.resume_call = ToolCall(
        id=f"code_{run.turn}", name="search_transactions",
        arguments={"date_from": start.isoformat(), "date_to": end.isoformat(), "direction": "debit"},
    )  # fmt: skip
    run.log.emit("clarification", "user", input={"answer": text[:120]}, result_brief="встречный вопрос посреди «кому платим?»: читаем выписку")
    return True


async def pick(orch: Orchestrator, run: Run, pending: PendingClarification) -> bool | None:
    """«первому, и не пятьсот, а сколько он выставил по счёту», «второму 450»: вариант выбран и новая сумма названа."""
    text = run.message
    options = _choices(pending)
    low = spoken(text)
    if not options or pending.topic != "counterparty":
        return None
    if "?" in text or intent.counts_only(text) or len(_places(low)) > 1:
        return None  # «а если первому 450?» — вопрос, а не ответ; «первому и второму по 450» — двое, одного из них не теряем
    by_invoice = PAY in (pending.operation, *pending.allowed_drafts) and BY_INVOICE_RE.search(low) is not None
    sums = intent.user_amounts(_without_refused(low)) if not by_invoice else []
    head = re.split(r"[,;.!]|\s+и\s+|\s+но\s+|\s+а\s+|\s+только\s+", low, maxsplit=1)[0]
    chosen = _ordinal(_without_sums(low), options)
    if chosen is None and (by_invoice or sums):
        chosen = next((o for o in options if o.id == dialog.match_answer(head, pending)), None)
    if chosen is None:
        if CITY_RE.search(low) and not payees.mentions(text, []):
            _ask(run, pending, texts.t("meanwhile.no_city", question=pending.base or pending.question))
            return False
        return None
    cp_id = str(chosen.payload["counterparty_id"])
    if by_invoice:
        return await _by_invoice(orch, run, pending, cp_id)
    if len(sums) != 1 or sums[0] <= 0 or not orch._takes_amount(pending):
        return None
    orch._apply_answer(run, pending, {"counterparty_id": cp_id, "amount": f"{sums[0]:.2f}"}, text)
    run.log.emit("clarification", "user", input={"answer": text[:120], "topic": pending.topic}, result_brief=text[:120])
    return True


def _without_sums(low: str) -> str:
    """Порядковые слова ищем без сумм: «второму 2 рубля» — второй, а не «2» ещё раз."""
    return re.sub(r"\d[\d ]*(?:[.,]\d{1,2})?\s*(?:byn|руб\w*|р\.?|коп\w*|тыс\w*|бел\w*)", " ", low)


def _without_refused(low: str) -> str:
    """«не пятьсот, а 450» — отвергнутая сумма не в счёт."""
    return re.sub(r"(?<![а-я])не\s+(?:\d[\d ]*(?:[.,]\d{1,2})?|[а-я]+(?:сот|ста|десят|дцать|тысяч\w*|сто|сорок))(?:\s+(?:руб\w*|byn|тысяч\w*))?", " ", low)


async def _by_invoice(orch: Orchestrator, run: Run, pending: PendingClarification, cp_id: str) -> bool:
    cp = await run.gw.get_counterparty(cp_id)
    run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    invoices = [i for i in await run.gw.list_invoices("incoming", counterparty_id=cp_id) if i.status in OPEN and i.amount > i.paid_amount]
    said = run.message
    payload: dict[str, Any] = {"counterparty_id": cp_id}
    orch._apply_answer(run, pending, payload, said)
    run.log.emit("clarification", "user", input={"answer": said[:120], "topic": pending.topic}, result_brief=said[:120])
    run.allowed_drafts, run.expected, run.resume_call = {PAY}, None, None
    if len(invoices) == 1:
        # одна — её сумма и её назначение: «500» из просьбы человек сам отверг
        run.code_only = True
        run.resume_call = ToolCall(id=f"code_{run.turn}", name=PAY, arguments={"counterparty_id": cp_id, "invoice_id": invoices[0].id})
        return True
    amounts = [a for a in intent.user_amounts(pending.root or pending.message) if a > 0]
    options = []
    for n, inv in enumerate(sorted(invoices, key=lambda i: i.due_date)[:MOST], start=1):
        rest = inv.amount - inv.paid_amount
        run.facts.text(texts.label("invoice_number"), inv.number, step=None, event=run.gw.last_event_id)
        run.facts.money(texts.label("max_amount"), rest, inv.currency, step=None, event=run.gw.last_event_id)
        label = texts.t("meanwhile.invoice", number=inv.number, amount=format_money(rest, inv.currency))
        options.append(Option(id=f"o{n}", label=label, payload={"counterparty_id": cp_id, "invoice_number": inv.number, "amount": f"{rest:.2f}"}))
    if not invoices and len(amounts) == 1:
        options.append(Option(id="o1", label=format_money(amounts[0]), payload={"counterparty_id": cp_id, "amount": f"{amounts[0]:.2f}"}))
    options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
    key = "many_invoices" if invoices else "no_invoices"
    run.clarification = Clarification(
        topic="amount", question=texts.t(f"meanwhile.{key}", payee=cp.name, count=len(invoices)), reason=texts.t("meanwhile.why"), options=options, operation=PAY,
    )  # fmt: skip
    if invoices:
        run.facts.text(texts.label("invoices_count"), str(len(invoices)), step=None, event=run.gw.last_event_id)
    run.clarify_call = ToolCall(id=f"ask_{run.turn}", name=PAY, arguments={"counterparty_id": cp_id})
    return False


def _ask(run: Run, pending: PendingClarification, question: str) -> None:
    run.root_message, run.parent = pending.root or pending.message, pending.trace_id
    run.qa, run.rounds = list(pending.qa), pending.rounds
    run.allowed_drafts, run.view.resolved = set(pending.allowed_drafts), dict(pending.resolved)
    run.message = run.view.message = pending.message
    run.clarification = Clarification(
        topic=pending.topic, question=question, reason=pending.reason, options=list(pending.options), operation=pending.operation,  # type: ignore[arg-type]
    )
    run.clarify_call = ToolCall(id=f"ask_{run.turn}", name=pending.operation, arguments=dict(pending.call_args or {}))


def unanswered(run: Run) -> str:
    """Модель на встречный вопрос ответила тем же вопросом слово в слово: говорим прямо, что ответить не вышло."""
    old, new = run.suspended, run.clarification
    if old is None or new is None or run.drafts or "?" not in (run.raw_message or run.message):
        return ""
    if new.topic != old.topic or {str(o.payload.get("counterparty_id")) for o in new.options} != {str(o.payload.get("counterparty_id")) for o in old.options}:
        return ""
    return texts.t("meanwhile.unanswered")

"""«Заплати за аренду как в том месяце»: повтор прошлого платежа — тот же получатель, та же сумма и то же назначение.

Раньше из таких слов собирался новый платёж с назначением «Оплата за аренду как в том месяце» (проверяющий с браузером,
п. 22). Повтор выбирает код, до модели: слова «как в прошлый раз» — не назначение. Назвал человек сумму — она главное, а
назначение остаётся прежним; назвал другое назначение («как в том месяце, но за ремонт») — это уже новый платёж.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import TYPE_CHECKING

from apps.agent.core import intent, payees, wishes
from apps.agent.core.references import spoken as S
from apps.agent.llm.base import ToolCall
from apps.agent.tools.payee_match import role_alias
from apps.common.bank import BankError, Counterparty

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

_MONTH = (
    r"(?:январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр|студзен|лют|сакавик|красавик|траун|чэрвен|липен|жниун|верасн|кастрычник|листапад|снежн)\w*"
)
AS_BEFORE_RE = re.compile(
    r"(?<![а-я])(?:как(?:\s+и)?|як(?:\s+и)?|так\s+же,?\s+как(?:\s+и)?|(?:то|все)\s+же(?:\s+самое)?,?\s+что(?:\s+и)?|столько\s+же,?\s+сколько(?:\s+и)?|тое\s+ж,?\s+што(?:\s+и)?)\s+"
    r"(?:(?:в|у|на)\s+)?(?:(?:том|тот|той|прошл\w+|минул\w+|предыдущ\w+|последн\w+)\s+(?:месяц\w*|раз\w*|год\w*|недел\w*)|тогда|раньше|раней|(?P<month>" + _MONTH + r"))"
)
# зарплата и обязательные платежи повторяются своими операциями, срок и условие — не повтор
NOT_REPEAT_RE = re.compile(r"(?<![а-я])(?:зарплат|зарабат|ведомост|налог|падатк|взнос|узнос|фсзн|подоходн|если|кажд|ежемес|напомн|отмен|адмян|покажи|пакажы|сколько|кольки|почему)")
FOR_RE = re.compile(r"(?<![а-я])(?:за|на)\s+(?P<what>[а-я]{4,}(?:\s+[а-я]{3,})?)")


async def _payee(run: Run) -> Counterparty | None:
    """Кому: имя из реплики или единственный получатель по роли («за интернет»)."""
    book = await payees.book(run)
    found = {c.id: c for m in payees.mentions(run.message, book) if payees.sure(run.message, m) for c in m.cps}
    if len(found) == 1:
        one = next(iter(found.values()))
        return None if payees.twins(one, book) and not payees.exact_said(run.message, one) else one
    if found or not (alias := role_alias(run.message)):
        return None
    hits = [m.counterparty for m in await run.gw.search_counterparties(alias) if m.score >= 0.85]
    return hits[0] if len(hits) == 1 else None


async def _last_purpose(run: Run, cp: Counterparty, today: date) -> str:
    best = None
    for acc in await run.gw.list_accounts():
        rows = await run.gw.list_transactions(acc.id, today - timedelta(days=120), today, counterparty_id=cp.id, direction="debit", limit=50)
        for tx in rows:
            if tx.category != "bank_fee" and (best is None or tx.booked_at > best.booked_at):
                best = tx
    return best.purpose if best is not None else ""


async def as_before(orch: Orchestrator, run: Run, low: str) -> bool:
    """Просьба повторить прошлый платёж: вызов готовит код. Не она — False, дальше обычный путь."""
    m = AS_BEFORE_RE.search(low)
    if m is None or "?" in run.message or NOT_REPEAT_RE.search(low) or not (wishes.pay_clause(low) or intent.PAY_RE.search(low)):
        return False
    if run.view.attachment is not None or run.qa or run.resume_call is not None or intent.several_asks(run.raw_message or run.message):
        return False
    amounts = {a for a in intent.user_amounts(run.message) if a > 0}
    if len(amounts) > 1 or run.view.unsure_amount is not None:
        return False
    rest = low[: m.start()] + " " + low[m.end() :]
    said = FOR_RE.search(rest)
    try:
        cp = await _payee(run)
        if cp is None:
            return False
        if said is not None and said.group("what").split()[0][:5] not in S(await _last_purpose(run, cp, orch.clock.today())):
            return False  # «как в том месяце, но за ремонт»: назначение новое
    except BankError:
        return False
    args: dict[str, str] = {"counterparty_id": cp.id}
    if m.group("month"):
        args["period"] = f"в {m.group('month')}"
    if amounts:
        args["amount"] = f"{amounts.pop():.2f}"
    run.expected = None
    run.allowed_drafts = {"repeat_payment"}
    run.code_calls = [ToolCall(id=f"code_{run.turn}", name="repeat_payment", arguments=args)]
    run.log.emit("verification", "system", result_brief="«как в прошлый раз»: повтор прошлого платежа готовит код")
    return True

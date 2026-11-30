"""«А когда последний раз платил налог и скока» — дата и сумма последнего платежа, а не итог за все годы (круг 3, А30).

Отвечает одна операция чтения: что последнее, решает дата в выписке банка. «Повтори последний платёж» — не сюда.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent.core import intent, payees
from apps.agent.llm.base import ToolCall
from apps.common.bank import BankError

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

LAST_RE = re.compile(r"(?<![а-я])(?:последн\w+|крайн\w+|апошн\w+)\s+(?:раз\w*|плат[еэ]ж\w*|оплат\w*|перевод\w*)")
PAID_RE = re.compile(
    r"(?<![а-я])(?:за|о|у|вы)?(?:плати(?:л|ли|ла)|плачива(?:л|ли|ла)|плаци(?:у|л|ли|ла))(?![а-я])|"
    r"(?<![а-я])(?:перечисл\w+л[аи]?|перев[еo]л[аи]?|переводил[аи]?|вн[еo]с(?:ла|ли)?|вносил[аи]?|отправ\w+л[аи]?|был[аои]?|ушел|ушло|ушла)(?![а-я])"
)
ASK_RE = re.compile(r"(?<![а-я])(?:когда|кали|какого\s+числа|как(?:ой|им)\s+(?:датой|числом)|давно|сколько|скока|скок|скольки|кольки|на\s+какую\s+сумму|какая\s+сумма)(?![а-я])")
DO_RE = re.compile(r"(?<![а-я])(?:повтор\w*|паутар\w*|продублир\w*|отмен\w*|подготов\w*|заплати|оплати|уплати|переведи|отправь|сделай|зраби)(?:те)?(?![а-я])")
KINDS = (
    ("fszn", r"фсзн|взнос|узнос|соцстрах"), ("tax", r"налог|подоходн|падатк|падатак|имнс"), ("rent", r"аренд|арэнд"),
    ("salary", r"зарплат|зарплац|заработн|зп(?![а-я])"), ("loan", r"кредит|крэдыт"), ("bank_fee", r"комисси"),
)  # fmt: skip


async def answer(run: Run, low: str) -> bool:
    """True — последнюю операцию покажет чтение, выбранное кодом."""
    if not (LAST_RE.search(low) and PAID_RE.search(low) and ASK_RE.search(low)) or DO_RE.search(low):
        return False
    if run.resume_call is not None or run.view.attachment is not None or intent.user_amounts(run.message):
        return False
    args = {"order": "latest", "direction": "debit"}
    kind = next((k for k, rx in KINDS if re.search(r"(?<![а-я])(?:" + rx + ")", low)), None)
    if kind is not None:
        args["category"] = kind
    else:
        try:
            found = {c.id: c for m in payees.mentions(run.message, await payees.book(run)) for c in m.cps}
        except BankError:
            return False
        if len(found) != 1:
            return False
        args["query"] = next(iter(found.values())).name
    run.allowed_drafts = set()
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="search_transactions", arguments=args)
    run.code_only = True
    run.log.emit("verification", "system", result_brief="«когда последний раз платил»: одна последняя операция, чтением")
    return True

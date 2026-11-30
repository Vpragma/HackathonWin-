"""Подсказка под ответом, которая называет дело целиком, понятна коду — без модели (круг 2 проверяющих, 26).

Под ответом про налоги экран предлагает «Подготовить налог на 325,00 BYN до 07.12.2026» (`apps/web/src/chat/nextReplies.ts`).
Нажатие уходит словами человека, и понять их надо одинаково всегда: сумма и срок уже однозначно называют платёж из календаря
банка. Не нашёлся ровно один такой — обычный путь: фраза разбирается, как любая другая.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from apps.agent.core.references import spoken as S
from apps.agent.llm.base import ToolCall
from apps.common.bank import BankError

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

TAX_RE = re.compile(
    r"^подготов(?:ить|ь|ьте)\s+(?:налог|взносы\s+в\s+фсзн|платеж\s+в\s+бюджет)\s+на\s+(?P<sum>\d[\d\s]{0,12}(?:,\d{2})?)\s*byn\s+до\s+(?P<d>\d{2})\.(?P<m>\d{2})\.(?P<y>\d{4})[\s.!]*$"
)


async def budget(orch: Orchestrator, run: Run) -> bool:
    """«Подготовить налог на 325,00 BYN до 07.12.2026» → платёж в бюджет по этой строке календаря. True — понято."""
    m = TAX_RE.match(re.sub(r"\s+", " ", S(run.message)).strip())
    if m is None:
        return False
    try:
        due = date(int(m["y"]), int(m["m"]), int(m["d"]))
        today = orch.clock.today()
        items = await run.gw.list_obligations(today - timedelta(days=60), today + timedelta(days=120))
    except (ValueError, BankError):
        return False
    amount = Decimal(m["sum"].replace(" ", "").replace(",", "."))
    found = [o for o in items if o.status != "paid" and o.amount == amount and o.due_date == due]
    if len(found) != 1:
        return False
    run.allowed_drafts = {"create_budget_payment"}
    run.resume_call = ToolCall(
        id=f"code_{run.turn}", name="create_budget_payment", arguments={"obligation_id": found[0].id}
    )
    return True

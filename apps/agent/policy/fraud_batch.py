"""Антимошенник по пакету платежей: кого и какую сумму сравнивать с обычным (docs/15, раздел 5).

Пакет — один документ без получателя, поэтому признаки «новый получатель», «физлицо» и «сумма намного больше обычной»
считаются по самому опасному получателю строк и по самому крупному платежу, а не по пакету целиком: иначе о знакомых
получателях говорилось бы «раньше вы им не платили». Прочитать получателей не удалось — пакет проверяется как раньше,
строже. Признаки из слов человека («безопасный счёт», «велели перевести») от этого не зависят и остаются «стопом».
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from apps.agent.policy.fraud import PERSON_KINDS
from apps.common.bank import BankError, Counterparty, Document
from apps.common.money import q

BATCH = "payment_batch"
LOOK_UPS = 30  # получателей вне прочитанной части справочника, которых дочитываем по одному


def _risk(cp: Counterparty) -> tuple[int, int, int]:
    new = (bool(cp.is_new) or not cp.payments_count) and cp.kind != "budget"
    return int(new), int(cp.kind in PERSON_KINDS), -(cp.payments_count or 0)


async def worst(ctx: Any, doc: Document) -> tuple[Counterparty | None, Decimal | None]:
    """Самый опасный получатель пакета и самый крупный платёж в нём. Не прочиталось — (None, сумма пакета)."""
    items = (doc.details or {}).get("items") or []
    ids = list(dict.fromkeys(str(i.get("counterparty_id") or "") for i in items))
    if not ids or "" in ids:
        return None, doc.amount
    try:
        book = {c.id: c for c in await ctx.gw.directory()}
        for cp_id in [i for i in ids if i not in book][:LOOK_UPS]:
            book[cp_id] = await ctx.gw.get_counterparty(cp_id)
        if any(i not in book for i in ids):
            return None, doc.amount
        largest = max(q(str(i["amount"])) for i in items)
    except (BankError, KeyError, ValueError):
        return None, doc.amount
    return max((book[i] for i in ids), key=_risk), largest

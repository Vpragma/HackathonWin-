"""Сколько можно заплатить сейчас — для кнопки «Заплатить …» под ошибкой."""

from __future__ import annotations

from decimal import Decimal

from apps.common.bank import Precheck
from apps.common.money import q


def payable(pre: Precheck) -> Decimal:
    """Хватает денег вместе с комиссией и пускают все пределы банка. Предложить больше предела — значит привести
    человека от одной ошибки к следующей. Нечего предложить — ноль; комиссию банк заранее не называет — тоже ноль:
    весь остаток с ней не пройдёт."""
    if not pre.fee_known:
        return Decimal("0.00")
    left = [x.remaining if x.remaining is not None else x.limit for x in pre.limits]
    return max(q(min([pre.available - pre.fee, *(x for x in left if x is not None)])), Decimal("0.00"))

"""Пополнение, которое назвал человек (запись 02.12 08:15, п. 4; снимок тестировщиков 22): «хватит ли мне до конца НГ,
если пополнение будет в 5000 бун» — 5 000 BYN приходят на счёт, а не уходят с него. Прогноз учитывает их во всех банках:
«С пополнением 5 000,00 BYN к 31.12.2026 не хватит 1 751,69 BYN». Сумма — словами человека, в `Decimal`."""

from __future__ import annotations

import re
from decimal import Decimal

from apps.agent.core import intent

# «пополнение будет в 5000», «если закину 5к», «придёт 3 000», «поступит оплата 1200», «положу ещё 500»
KEY_RE = re.compile(
    r"(?<![а-я])(?:пополнени\w*|пополн(?:ю|им|ят|ит|ится|юсь)\w*|поступлени\w*|поступ(?:ит|ят|ят|ило)|"
    r"прид(?:ет|ут)|прилетит|капнет|закин(?:у|ут|ет|ем)|полож(?:у|ат|им)|долож(?:у|ат|им)|"
    r"внес(?:у|ут|ет|ем)|занес(?:у|ут)|получу|заплатят\s+мне|переведут\s+мне)(?P<tail>[^?!.;]{0,40})"
)


def said(message: str | None) -> Decimal | None:
    """Сумма пополнения из реплики или None. Первое число после слова «пополнение» и похожих."""
    low = (message or "").lower().replace("ё", "е")
    found = KEY_RE.search(low)
    if found is None:
        return None
    amounts = intent.user_amounts(intent.normalize_money(found.group("tail"))[0])
    amount = amounts[0] if amounts else None
    return amount.quantize(Decimal("0.01")) if amount is not None and amount > 0 else None

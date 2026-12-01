"""Почему «доступно» не равно остатку (круг 4): причину называет банк, а не знак разницы.

Доступно больше остатка — овердрафт, меньше — зарезервировано; не назвал банк причины — нет её и в ответе. Текст модели
с причиной, которой в данных этого хода нет («разница — это уже зарезервированные суммы»), не показываем.
"""

from __future__ import annotations

import re

HELD_RE = re.compile(
    r"(?:за)?резервир\w*|в\s+резерве|заморо\w*|холд\w*"
    r"|(?:удерж|заблокир)\w*\s+(?:сумм|деньг|средств)\w*|(?:сумм|деньг|средств)\w*\s+(?:\w+\s+){0,2}(?:удерж|заблокир)\w*",
    re.IGNORECASE,
)
OVERDRAFT_RE = re.compile(r"овердрафт\w*|кредитн\w+\s+лини\w*", re.IGNORECASE)
NO_RE = re.compile(
    r"(?<![а-яё])(?:нет|без|не\s+подключ\w*|не\s+оформ\w*|не\s+назв\w*|предлага\w*)(?![а-яё])", re.IGNORECASE
)
WHY_RE = re.compile(
    r"разниц\w*[^.!?]{0,60}?(?:—|–|\sэто\s|из-за|потому|объясн\w*|приход\w*|связан\w*)", re.IGNORECASE
)


def wrong(text: str, funds: set[str] | None) -> list[str]:
    """Слова о причине разницы, которых банк не говорил. `funds` — что он назвал: «overdraft», «held»; None — остатков
    этим ходом не читали."""
    out: list[str] = []
    known = funds or set()
    for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text or ""):
        held, over = HELD_RE.search(sentence), OVERDRAFT_RE.search(sentence)
        if NO_RE.search(sentence):
            continue
        if held and "held" not in known:
            out.append(held.group(0))
        elif over and funds is not None and "overdraft" not in known:
            out.append(over.group(0))
        elif funds is not None and WHY_RE.search(sentence) and not (held or over):
            out.append("причина разницы, которой банк не назвал")
    return out

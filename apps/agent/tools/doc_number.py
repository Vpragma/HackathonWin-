"""Документ по номеру, который назвал человек. У одних банков номер — просто число, у других — «ПП-4012/26»: человек
называет цифры, поэтому сначала сверяем номер целиком, а нет такого — по цифрам, если подошёл ровно один документ."""

from __future__ import annotations

import re
from collections.abc import Iterable

from apps.common.bank import Document


def _plain(number: str) -> str:
    return re.sub(r"[\s№]", "", number or "").upper()


def by_number(docs: Iterable[Document], said: str) -> Document | None:
    rows, wanted = list(docs), _plain(said)
    exact = next((d for d in rows if _plain(d.number) == wanted), None)
    if exact is not None:
        return exact
    digits = re.sub(r"\D", "", wanted)
    if not digits:
        return None
    alike = [d for d in rows if digits in (re.sub(r"\D", "", d.number), *re.findall(r"\d+", d.number))]
    return alike[0] if len(alike) == 1 else None

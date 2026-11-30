"""Получатель по номеру из банка. Номер у каждого банка свой («cp_7», «P-303», UUID, просто число), поэтому узнаём его
не по виду строки, а по справочнику: есть там такой — это номер, нет — это имя или слова человека."""

from __future__ import annotations

import re
from typing import Any

from apps.common.bank import BankError, BankErrorCode, Counterparty

# Номером не бывает то, что человек пишет словами: пробелы и кириллица. Остальное решает банк.
WORDS_RE = re.compile(r"[\sа-яёіў«»\"]", re.IGNORECASE)
# УНП и номер счёта — реквизиты: по ним сначала ищут, а не открывают карточку.
REQUISITE_RE = re.compile(r"\d{9}|[A-Z]{2}\d{2}[A-Z0-9]{10,30}", re.IGNORECASE)
NO_SUCH = frozenset({BankErrorCode.NOT_FOUND, BankErrorCode.INVALID_REQUISITES})


def may_be_id(value: str) -> bool:
    return bool(value) and len(value) <= 80 and WORDS_RE.search(value) is None


async def payee_by_id(gw: Any, value: str, *, requisites: bool = False) -> Counterparty | None:
    """Карточка по номеру; такого номера у клиента нет — None. `requisites` — поиск по реквизитам уже был."""
    if not may_be_id(value) or (not requisites and REQUISITE_RE.fullmatch(value)):
        return None
    try:
        return await gw.get_counterparty(value)
    except BankError as err:
        if err.code not in NO_SUCH:
            raise
        return None

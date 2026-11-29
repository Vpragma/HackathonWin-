"""Проверка реквизитов белорусского платежа без обращения к банку: контрольные суммы IBAN и УНП.

Помощник проверяет так реквизиты из файла счёта до того, как что-то отправить в банк (docs/14, раздел 1, пункт 4).
Правила — те же, что у банка: IBAN по ISO 13616 (остаток от деления на 97 — единица), УНП — девять цифр, девятая —
контрольная (веса 29, 23, 19, 17, 13, 7, 5, 3 по модулю 11; остаток 10 — такой номер не выдаётся).
"""

from __future__ import annotations

import re

IBAN_RE = re.compile(r"^BY\d{2}[A-Z0-9]{4}\d{4}[A-Z0-9]{16}$")
UNP_RE = re.compile(r"^\d{9}$")
UNP_WEIGHTS = (29, 23, 19, 17, 13, 7, 5, 3)


def compact(value: str | None) -> str:
    """Без пробелов и в верхнем регистре: IBAN пишут группами по четыре знака."""
    return re.sub(r"\s+", "", value or "").upper()


def iban_checksum_ok(iban: str | None) -> bool:
    """IBAN Беларуси: 28 знаков, BY и верная контрольная сумма."""
    value = compact(iban)
    if not IBAN_RE.match(value):
        return False
    rearranged = value[4:] + value[:4]
    return int("".join(str(int(ch, 36)) for ch in rearranged)) % 97 == 1


def unp_checksum_ok(unp: str | None) -> bool:
    """УНП: девять цифр, последняя — контрольная."""
    value = compact(unp)
    if not UNP_RE.match(value):
        return False
    rest = sum(int(d) * w for d, w in zip(value[:8], UNP_WEIGHTS, strict=True)) % 11
    return rest != 10 and rest == int(value[8])

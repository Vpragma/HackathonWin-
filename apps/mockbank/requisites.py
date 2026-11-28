"""Реквизиты: IBAN, УНП и БИК — проверка и построение вымышленных номеров.

IBAN в Беларуси — 28 знаков: `BY` + 2 контрольные цифры + 4 знака кода банка + 4 цифры балансового счёта
+ 16 знаков номера счёта. Контрольные цифры — ISO 13616 (остаток от деления на 97 должен быть 1).

УНП — 9 цифр; девятая — контрольная: сумма первых восьми цифр с весами 29, 23, 19, 17, 13, 7, 5, 3
по модулю 11. Остаток 10 означает, что такой номер выдать нельзя.

Все номера в имитации вымышленные: коды банков начинаются на `X` (таких кодов у белорусских банков нет),
УНП начинаются на `99`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

IBAN_LENGTH = 28
IBAN_COUNTRY = "BY"
_IBAN_RE = re.compile(r"^BY\d{2}[A-Z0-9]{4}\d{4}[A-Z0-9]{16}$")
_BIC_RE = re.compile(r"^[A-Z0-9]{4}BY[A-Z0-9]{2}([A-Z0-9]{3})?$")
_UNP_RE = re.compile(r"^\d{9}$")
UNP_WEIGHTS = (29, 23, 19, 17, 13, 7, 5, 3)

# Префиксы вымышленных реквизитов: по ним тест данных проверяет, что настоящие номера не попали в имитацию.
FICTIONAL_BANK_PREFIX = "X"
FICTIONAL_UNP_PREFIX = "99"


@dataclass(frozen=True)
class Problem:
    """Что не так с реквизитом. `reason` — из общего словаря кодов INVALID_REQUISITES."""

    field: str
    reason: str  # format | checksum | bank_mismatch | required
    message: str


def compact(value: str) -> str:
    """Убрать пробелы и привести к верхнему регистру: человек пишет IBAN группами по четыре знака."""
    return re.sub(r"\s+", "", value or "").upper()


def _iban_digits(rearranged: str) -> int:
    return int("".join(str(int(ch, 36)) for ch in rearranged))


def iban_check_digits(bban: str, country: str = IBAN_COUNTRY) -> str:
    """Контрольные цифры для BBAN (всё после первых четырёх знаков IBAN)."""
    value = _iban_digits(compact(bban) + country + "00")
    return f"{98 - value % 97:02d}"


def make_iban(bank_code: str, balance_account: str, number: str) -> str:
    """Собрать IBAN с верной контрольной суммой: make_iban("XUCB", "3013", "0000000100010001")."""
    bank_code, number = compact(bank_code), compact(number)
    if len(bank_code) != 4 or len(balance_account) != 4 or not balance_account.isdigit() or len(number) != 16:
        raise ValueError("Код банка — 4 знака, балансовый счёт — 4 цифры, номер — 16 знаков")
    bban = bank_code + balance_account + number
    return IBAN_COUNTRY + iban_check_digits(bban) + bban


def iban_checksum_ok(iban: str) -> bool:
    iban = compact(iban)
    return _iban_digits(iban[4:] + iban[:4]) % 97 == 1


def iban_bank_code(iban: str) -> str:
    return compact(iban)[4:8]


def validate_iban(iban: str | None, field: str = "payee.iban") -> Problem | None:
    """None — IBAN годится. Иначе — первая найденная проблема."""
    value = compact(iban or "")
    if not value:
        return Problem(field, "required", "Не указан IBAN")
    if len(value) != IBAN_LENGTH or not _IBAN_RE.match(value):
        return Problem(field, "format", "IBAN должен содержать 28 знаков и начинаться с BY")
    if not iban_checksum_ok(value):
        return Problem(field, "checksum", "Контрольная сумма IBAN не сходится")
    return None


def bic_bank_code(bic: str) -> str:
    return compact(bic)[:4]


def validate_bic(bic: str | None, field: str = "payee.bic") -> Problem | None:
    value = compact(bic or "")
    if not value:
        return Problem(field, "required", "Не указан БИК банка получателя")
    if not _BIC_RE.match(value):
        return Problem(field, "format", "БИК — 8 или 11 знаков, с 5-го по 6-й — BY")
    return None


def validate_iban_matches_bic(iban: str, bic: str, field: str = "payee.iban") -> Problem | None:
    """Код банка в IBAN совпадает с первыми четырьмя знаками БИК."""
    if iban_bank_code(iban) != bic_bank_code(bic):
        return Problem(field, "bank_mismatch", "Счёт открыт не в том банке, чей БИК указан")
    return None


def unp_check_digit(first8: str) -> int | None:
    """Контрольная цифра УНП по первым восьми цифрам. None — номер с такими цифрами недопустим."""
    if len(first8) != 8 or not first8.isdigit():
        raise ValueError("Нужно ровно восемь цифр")
    rest = sum(int(d) * w for d, w in zip(first8, UNP_WEIGHTS, strict=True)) % 11
    return None if rest == 10 else rest


def unp_checksum_ok(unp: str) -> bool:
    unp = compact(unp)
    if not _UNP_RE.match(unp):
        return False
    digit = unp_check_digit(unp[:8])
    return digit is not None and digit == int(unp[8])


def make_unp(first8: str) -> str:
    """Дописать контрольную цифру. Если для этих восьми цифр номер недопустим — ValueError."""
    digit = unp_check_digit(first8)
    if digit is None:
        raise ValueError(f"Для {first8} контрольной цифры нет: такой УНП не выдаётся")
    return first8 + str(digit)


def next_unp(first8: str) -> str:
    """Первый допустимый УНП, начиная с этих восьми цифр и дальше по порядку."""
    value = int(first8)
    while True:
        candidate = f"{value:08d}"
        if unp_check_digit(candidate) is not None:
            return make_unp(candidate)
        value += 1


def validate_unp(unp: str | None, field: str = "payee.unp") -> Problem | None:
    value = compact(unp or "")
    if not value:
        return Problem(field, "required", "Не указан УНП получателя")
    if not _UNP_RE.match(value):
        return Problem(field, "format", "УНП — девять цифр")
    if not unp_checksum_ok(value):
        return Problem(field, "checksum", "Контрольная цифра УНП не сходится")
    return None


def format_iban(iban: str) -> str:
    """BY97XUCB30130000000100010001 → «BY97 XUCB 3013 0000 0001 0001 0001» — для показа человеку."""
    value = compact(iban)
    return " ".join(value[i : i + 4] for i in range(0, len(value), 4))


def iban_tail(iban: str, n: int = 4) -> str:
    """Последние знаки IBAN — для SMS с кодом подписи: «…0001»."""
    return compact(iban)[-n:]

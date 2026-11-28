"""Проверка IBAN, УНП и БИК: верные номера проходят, испорченные — нет, причина названа."""

from __future__ import annotations

import pytest

from apps.mockbank import requisites as rq

GOOD_IBAN = "BY97XUCB30130000000100010001"


def test_make_iban_builds_valid_checksum() -> None:
    iban = rq.make_iban("XUCB", "3013", "0000000100010001")
    assert iban == GOOD_IBAN
    assert len(iban) == 28
    assert rq.iban_checksum_ok(iban)
    assert rq.validate_iban(iban) is None


@pytest.mark.parametrize(
    ("bank", "balance", "number"),
    [
        ("XYAS", "3012", "0000004180000001"),
        ("XKAZ", "3602", "00000000000000A7"),
        ("XZOR", "3404", "1234567890123456"),
    ],
)
def test_make_iban_many(bank: str, balance: str, number: str) -> None:
    assert rq.validate_iban(rq.make_iban(bank, balance, number)) is None


def test_iban_with_spaces_and_lowercase_is_accepted() -> None:
    assert rq.validate_iban("by97 xucb 3013 0000 0001 0001 0001") is None
    assert rq.format_iban(GOOD_IBAN) == "BY97 XUCB 3013 0000 0001 0001 0001"
    assert rq.iban_tail(GOOD_IBAN) == "0001"


def test_iban_one_wrong_digit_fails_checksum() -> None:
    broken = GOOD_IBAN[:-1] + "2"
    problem = rq.validate_iban(broken)
    assert problem is not None and problem.reason == "checksum" and problem.field == "payee.iban"


def test_iban_swapped_digits_fail_checksum() -> None:
    i = next(i for i in range(8, 27) if GOOD_IBAN[i] != GOOD_IBAN[i + 1])
    broken = GOOD_IBAN[:i] + GOOD_IBAN[i + 1] + GOOD_IBAN[i] + GOOD_IBAN[i + 2 :]
    assert broken != GOOD_IBAN
    assert rq.validate_iban(broken).reason == "checksum"


@pytest.mark.parametrize(
    "value",
    ["BY97XUCB3013000000010001000", "DE97XUCB30130000000100010001", "BY97XUCB30A30000000100010001", "BYXX"],
)
def test_iban_bad_format(value: str) -> None:
    assert rq.validate_iban(value).reason == "format"


def test_iban_required() -> None:
    assert rq.validate_iban("").reason == "required"
    assert rq.validate_iban(None).reason == "required"


def test_make_iban_rejects_bad_parts() -> None:
    with pytest.raises(ValueError):
        rq.make_iban("XUC", "3013", "0000000100010001")
    with pytest.raises(ValueError):
        rq.make_iban("XUCB", "30A3", "0000000100010001")


def test_bic_format_and_bank_match() -> None:
    assert rq.validate_bic("XUCBBY2X") is None
    assert rq.validate_bic("XUCBBY2XXXX") is None
    assert rq.validate_bic("XUCBRU2X").reason == "format"
    assert rq.validate_bic("").reason == "required"
    assert rq.validate_iban_matches_bic(GOOD_IBAN, "XUCBBY2X") is None
    assert rq.validate_iban_matches_bic(GOOD_IBAN, "XYASBY2X").reason == "bank_mismatch"


def test_unp_check_digit_known_values() -> None:
    # Посчитано вручную: 9·29 + 9·23 + 1·19 + 0 + 0 + 0 + 0 + 1·3 = 490; 490 mod 11 = 6.
    assert rq.unp_check_digit("99100001") == 6
    assert rq.make_unp("99100001") == "991000016"
    assert rq.unp_checksum_ok("991000016")
    assert rq.validate_unp("991000016") is None


def test_unp_wrong_check_digit() -> None:
    assert rq.validate_unp("991000017").reason == "checksum"


@pytest.mark.parametrize("value", ["99100001", "9910000160", "99100001A", "УНП"])
def test_unp_bad_format(value: str) -> None:
    assert rq.validate_unp(value).reason == "format"


def test_unp_remainder_ten_is_never_valid() -> None:
    # Найти восемь цифр с остатком 10 и убедиться, что ни одна девятая цифра не подходит.
    first8 = next(f"{n:08d}" for n in range(99100000, 99200000) if rq.unp_check_digit(f"{n:08d}") is None)
    for digit in range(10):
        assert not rq.unp_checksum_ok(first8 + str(digit))
    with pytest.raises(ValueError):
        rq.make_unp(first8)
    assert rq.unp_checksum_ok(rq.next_unp(first8))

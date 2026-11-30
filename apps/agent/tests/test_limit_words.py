"""Предел одного платежа со временем не обновляется: ждать его «обновления» помощник не советует."""

from __future__ import annotations

from apps.agent.explain.errors import explain_bank_error
from apps.common.bank import BankError, BankErrorCode


def words(kind: str) -> str:
    err = BankError(BankErrorCode.LIMIT_EXCEEDED, details={"limit_kind": kind, "reason": kind})
    info = explain_bank_error(err, values={
        "limit": "3 000,00 BYN", "total": "4 000,00 BYN", "excess": "1 000,00 BYN", "max_amount": "3 000,00 BYN",
        "reset_date": "02.12.2026",
    })  # fmt: skip
    return info.next_text if hasattr(info, "next_text") else str(info.model_dump())


def test_single_limit_is_not_renewed():
    said = words("single")
    assert "3 000,00 BYN" in said and "02.12.2026" not in said and "лимит обновится" not in said


def test_daily_limit_is_renewed_tomorrow():
    assert "02.12.2026" in words("daily")

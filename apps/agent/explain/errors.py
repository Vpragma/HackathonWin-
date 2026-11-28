"""Разбор ошибки банка по четырём пунктам: что случилось, почему, что уже сделано, что можно сделать.

Код ошибки человеку как есть не показывается. Значения для текста берутся из `details` ошибки
(контракт `ERROR_DETAILS`) и из того, что операция знает сама (счёт, сумма, номер документа).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from apps.agent import texts
from apps.common.agent_response import ErrorInfo
from apps.common.bank import BankError, BankErrorCode
from apps.common.money import format_money


def _money(value: Any, currency: str = "BYN") -> str | None:
    if value is None or value == "":
        return None
    try:
        return format_money(Decimal(str(value)), currency)
    except (InvalidOperation, ValueError, TypeError):
        return None


def _lookup(section: str, key: str | None) -> str | None:
    if not key:
        return None
    return texts.t_or(f"{section}.{key}", "") or None


def values_from_details(err: BankError, currency: str = "BYN") -> dict[str, Any]:
    d = err.details or {}
    out: dict[str, Any] = {}
    code = err.code
    if d.get("attempts") is not None:
        out["attempts"] = str(d["attempts"])
    if code is BankErrorCode.INSUFFICIENT_FUNDS:
        out["available"] = _money(d.get("available"), currency)
        out["required"] = _money(d.get("required"), currency)
        out["fee"] = _money(d.get("fee"), currency)
        try:
            out["shortfall"] = _money(Decimal(str(d["required"])) - Decimal(str(d["available"])), currency)
        except (KeyError, InvalidOperation, TypeError):
            pass
    elif code is BankErrorCode.INVALID_REQUISITES:
        field = (err.field or d.get("field") or "").replace(".", "_")
        out["field"] = _lookup("requisite_fields", field) or texts.t_or("requisite_fields.payee_iban", "реквизиты")
        out["problem"] = _lookup("requisite_problems", d.get("reason")) or texts.t_or(
            "requisite_problems.format", "неверный формат"
        )
    elif code is BankErrorCode.ACCOUNT_BLOCKED:
        out["reason"] = _lookup("block_reasons", d.get("reason"))
    elif code is BankErrorCode.LIMIT_EXCEEDED:
        out["limit_name"] = _lookup("limit_names", d.get("limit_kind"))
        out["limit"] = _money(d.get("limit"), currency)
    elif code is BankErrorCode.NOT_FOUND:
        out["object"] = _lookup("objects", d.get("entity"))
    elif code is BankErrorCode.ALREADY_PROCESSED:
        status = d.get("status")
        if status:
            out["status"] = texts.t_or(f"doc_status.{status}.label", str(status))
    elif code is BankErrorCode.SIGNATURE_INVALID:
        if "attempts_left" in d:
            out["attempts"] = str(d["attempts_left"])
    return {k: v for k, v in out.items() if v is not None}


def explain_bank_error(
    err: BankError,
    *,
    stage: str | None = None,
    values: dict[str, Any] | None = None,
    done_extra: list[str] | None = None,
    currency: str = "BYN",
) -> ErrorInfo:
    merged = {**values_from_details(err, currency), **(values or {})}
    reason = err.details.get("reason") if err.details else None
    if err.code is BankErrorCode.ALREADY_PROCESSED and not reason:
        reason = err.details.get("status")
    return texts.error_info(
        err.code.value,
        stage=stage,
        reason=str(reason) if reason else None,
        field=err.field,
        values=merged,
        done_extra=done_extra,
    )


def explain_agent_error(code: str, values: dict[str, Any] | None = None) -> ErrorInfo:
    return texts.error_info(code, values=values or {})

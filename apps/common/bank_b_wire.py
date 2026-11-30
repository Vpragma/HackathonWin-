"""Формат API банка Б — то, что было бы написано в его документации для партнёров.

Банк Б отдаёт те же по смыслу данные, что и банк А, но в своём формате. Этот модуль — единственное место,
где формат описан: им пользуются и имитация банка (`apps/mockbank_b`), и адаптер помощника
(`apps/agent/gateway/bank_b.py`). Ядро помощника о формате не знает ничего: оно видит только `BankGateway`.

Чем банк Б отличается от банка А:

| Что | Банк А | Банк Б |
|---|---|---|
| Адрес | `/v1/accounts/{id}/balance` | `/open-api/v2/ledgers/{id}/rest` |
| Пропуск | `Authorization: Bearer <пропуск>` | `X-Session-Key: <пропуск>` |
| Служебные заголовки | `X-Trace-Id`, `Idempotency-Key`, `X-Channel` | `X-Request-Chain`, `X-Unique-Key`, `X-Source` |
| Имена полей | `counterparty_id`, `amount`, `status` | `beneficiaryId`, `sum`, `state` |
| Деньги и дробные числа | строка `"1250.00"` | число с фиксированной точкой `{"units": 125000, "scale": 2}` |
| Статус документа | `DRAFT`, `AWAITING_SIGNATURE`, … | `DOC_NEW`, `DOC_TO_SIGN`, … |
| Успех | само тело | конверт `{"ok": true, "data": …}` |
| Ошибка | `{"error": {"code", "message", "field", "details"}}` | `{"ok": false, "fault": {"kind", "text", "at"}}` |

Все преобразования обратимы: `from_b(to_b(x)) == x` для любого ответа банка А. Это проверяет тест
`apps/mockbank_b/tests/test_wire.py` на каждом маршруте чтения.
"""

from __future__ import annotations

import re
from typing import Any

from apps.common.bank import HEADER_AUTH, HEADER_CHANNEL, HEADER_IDEMPOTENCY, HEADER_TRACE, BankErrorCode, DocStatus

BANK_B_PREFIX = "/open-api/v2"

# --- заголовки ------------------------------------------------------------------------------------------------
B_HEADER_SESSION = "X-Session-Key"  # пропуск целиком, без слова Bearer
B_HEADER_TRACE = "X-Request-Chain"
B_HEADER_IDEMPOTENCY = "X-Unique-Key"
B_HEADER_CHANNEL = "X-Source"

# --- разделы адреса: А → Б ------------------------------------------------------------------------------------
SEGMENTS: dict[str, str] = {
    "client": "customer",
    "accounts": "ledgers",
    "balance": "rest",
    "transactions": "movements",
    "counterparties": "beneficiaries",
    "invoices": "bills",
    "documents": "orders",
    "draft": "prepared",
    "cancel": "revoke",
    "sign": "confirm",
    "signature-code": "confirm-code",
    "payments": "pay",
    "precheck": "dry-run",
    "obligations": "duties",
    "fx-rates": "exchange",
    "statement": "extract",
    "statement-report": "extract-report",
    "loans": "credits",
    "capabilities": "abilities",
    "overdraft": "credit-line",
}
SEGMENTS_BACK = {b: a for a, b in SEGMENTS.items()}

# --- имена полей и параметров: А → Б. Остальные имена вида snake_case становятся camelCase -----------------------
KEYS: dict[str, str] = {
    "amount": "sum",
    "currency": "ccy",
    "counterparty": "beneficiary",
    "counterparty_id": "beneficiaryId",
    "counterparty_name": "beneficiaryName",
    "purpose": "payDetails",
    "status": "state",
    "iban": "accountNo",
    "unp": "taxId",
    "items": "rows",
    "next_cursor": "nextPage",
    "cursor": "pageToken",
    "account_id": "ledgerId",
    "from_account_id": "debitLedgerId",
    "to_account_id": "creditLedgerId",
    "document_id": "orderId",
    "number": "regNo",
    "balance": "rest",
    "available": "freeRest",
    "date_from": "since",
    "date_to": "until",
    "fee": "commission",
    "q": "search",
}
KEYS_BACK = {b: a for a, b in KEYS.items()}

# --- статусы документа: А → Б ---------------------------------------------------------------------------------
DOC_STATES: dict[str, str] = {
    DocStatus.DRAFT.value: "DOC_NEW",
    DocStatus.AWAITING_SIGNATURE.value: "DOC_TO_SIGN",
    DocStatus.SIGNED.value: "DOC_SIGNED",
    DocStatus.ACCEPTED.value: "DOC_IN_WORK",
    DocStatus.EXECUTED.value: "DOC_DONE",
    DocStatus.REJECTED.value: "DOC_REFUSED",
    DocStatus.CANCELLED.value: "DOC_REVOKED",
    DocStatus.EXPIRED.value: "DOC_OUTDATED",
}
DOC_STATES_BACK = {b: a for a, b in DOC_STATES.items()}

# --- коды ошибок: А → Б ---------------------------------------------------------------------------------------
FAULTS: dict[str, str] = {
    BankErrorCode.INSUFFICIENT_FUNDS.value: "E_NO_FUNDS",
    BankErrorCode.INVALID_REQUISITES.value: "E_BAD_DETAILS",
    BankErrorCode.ACCOUNT_BLOCKED.value: "E_LEDGER_LOCKED",
    BankErrorCode.LIMIT_EXCEEDED.value: "E_OVER_LIMIT",
    BankErrorCode.NOT_FOUND.value: "E_NO_SUCH",
    BankErrorCode.AMBIGUOUS.value: "E_SEVERAL",
    BankErrorCode.DUPLICATE_SUSPECTED.value: "E_TWIN",
    BankErrorCode.COMPLIANCE_HOLD.value: "E_ON_REVIEW",
    BankErrorCode.BANK_UNAVAILABLE.value: "E_DOWN",
    BankErrorCode.STATUS_UNKNOWN.value: "E_UNSURE",
    BankErrorCode.ALREADY_PROCESSED.value: "E_DONE_BEFORE",
    BankErrorCode.ACCESS_DENIED.value: "E_FORBIDDEN",
    BankErrorCode.SIGNATURE_INVALID.value: "E_BAD_CONFIRM",
}
FAULTS_BACK = {b: a for a, b in FAULTS.items()}

_SNAKE_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)+$")
_CAMEL_RE = re.compile(r"^[a-z][a-z0-9]*(?:[A-Z][a-z0-9]*)+$")
_DECIMAL_RE = re.compile(r"^(-?)(\d+)\.(\d+)$")


# --- имена ----------------------------------------------------------------------------------------------------
def key_to_b(key: str) -> str:
    if key in KEYS:
        return KEYS[key]
    if _SNAKE_RE.match(key):
        head, *rest = key.split("_")
        return head + "".join(part[:1].upper() + part[1:] for part in rest)
    return key


def key_from_b(key: str) -> str:
    if key in KEYS_BACK:
        return KEYS_BACK[key]
    if _CAMEL_RE.match(key):
        return re.sub(r"[A-Z]", lambda m: "_" + m.group(0).lower(), key)
    return key


def field_to_b(field: str | None) -> str | None:
    """Путь к полю в ошибке: «counterparty.iban» → «beneficiary.accountNo»."""
    return ".".join(key_to_b(part) for part in field.split(".")) if field else field


def field_from_b(field: str | None) -> str | None:
    return ".".join(key_from_b(part) for part in field.split(".")) if field else field


# --- значения -------------------------------------------------------------------------------------------------
def _decimal_to_b(text: str) -> Any:
    m = _DECIMAL_RE.match(text)
    if m is None:
        return text
    sign, whole, frac = m.groups()
    if (whole != "0" and whole.startswith("0")) or len(frac) > 12:
        return text  # «007.50» и длинные хвосты — не число банка, оставляем строкой
    units = int(whole + frac)
    if sign and units == 0:
        return text  # «-0.00» обратно стало бы «0.00»
    return {"units": -units if sign else units, "scale": len(frac)}


def _is_fixed_point(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"units", "scale"}
        and isinstance(value["units"], int)
        and not isinstance(value["units"], bool)
        and isinstance(value["scale"], int)
        and not isinstance(value["scale"], bool)
        and 1 <= value["scale"] <= 12
    )


def _decimal_from_b(value: dict[str, int]) -> str:
    units, scale = value["units"], value["scale"]
    digits = str(abs(units)).rjust(scale + 1, "0")
    return ("-" if units < 0 else "") + digits[:-scale] + "." + digits[-scale:]


def _state_to_b(value: Any) -> Any:
    if isinstance(value, str):
        return DOC_STATES.get(value, value)
    if isinstance(value, list):
        return [_state_to_b(v) for v in value]
    return value


def _state_from_b(value: Any) -> Any:
    if isinstance(value, str):
        return DOC_STATES_BACK.get(value, value)
    if isinstance(value, list):
        return [_state_from_b(v) for v in value]
    return value


def to_b(value: Any) -> Any:
    """Тело в формате банка А → тело в формате банка Б."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            new = to_b(item)
            if key == "status":
                new = _state_to_b(new)
            out[key_to_b(key) if isinstance(key, str) else key] = new
        return out
    if isinstance(value, list):
        return [to_b(item) for item in value]
    if isinstance(value, str):
        return _decimal_to_b(value)
    return value


def from_b(value: Any) -> Any:
    """Тело в формате банка Б → тело в формате банка А."""
    if _is_fixed_point(value):
        return _decimal_from_b(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            new = from_b(item)
            if key == KEYS["status"]:
                new = _state_from_b(new)
            out[key_from_b(key) if isinstance(key, str) else key] = new
        return out
    if isinstance(value, list):
        return [from_b(item) for item in value]
    return value


# --- адрес и параметры ----------------------------------------------------------------------------------------
def path_to_b(path: str) -> str:
    """«/accounts/acc_1/balance» → «/open-api/v2/ledgers/acc_1/rest». Путь — без префикса `/v1`."""
    parts = [SEGMENTS.get(part, part) for part in path.split("/")]
    return BANK_B_PREFIX + "/".join(parts)


def path_from_b(path: str) -> str | None:
    """Обратно; None — адрес не из API банка Б."""
    if not path.startswith(BANK_B_PREFIX + "/"):
        return None
    parts = [SEGMENTS_BACK.get(part, part) for part in path[len(BANK_B_PREFIX) :].split("/")]
    return "/".join(parts)


def params_to_b(params: dict[str, Any] | list[tuple[str, Any]] | None) -> list[tuple[str, Any]]:
    """Параметры строки запроса: имена — по словарю, статус документа — кодом банка Б, дробные — строкой как есть."""
    pairs = list(params.items()) if isinstance(params, dict) else list(params or [])
    out: list[tuple[str, Any]] = []
    for key, value in pairs:
        values = value if isinstance(value, (list, tuple)) else [value]
        for one in values:
            out.append((key_to_b(key), _state_to_b(one) if key == "status" else one))
    return out


def params_from_b(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(key_from_b(key), _state_from_b(value) if key == KEYS["status"] else value) for key, value in pairs]


# --- конверт и ошибки -----------------------------------------------------------------------------------------
def ok_to_b(payload: Any) -> dict[str, Any]:
    return {"ok": True, "data": to_b(payload)}


def error_to_b(payload: Any) -> dict[str, Any]:
    """{"error": {...}} банка А → {"ok": false, "fault": {...}} банка Б."""
    err = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(err, dict):
        return {
            "ok": False,
            "fault": {"kind": FAULTS[BankErrorCode.BANK_UNAVAILABLE.value], "text": "", "at": None, "info": {}},
        }
    code = str(err.get("code") or "")
    return {
        "ok": False,
        "fault": {
            "kind": FAULTS.get(code, "E_" + code),
            "text": err.get("message") or "",
            "at": field_to_b(err.get("field")),
            "info": to_b(err.get("details") or {}),
        },
    }


def is_fault(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("ok") is False and isinstance(payload.get("fault"), dict)


def error_from_b(payload: Any) -> dict[str, Any] | None:
    """Обратно: тело ошибки банка Б → {"error": {...}} общего контракта. None — тело не по формату банка Б."""
    if not is_fault(payload):
        return None
    fault = payload["fault"]
    kind = str(fault.get("kind") or "")
    code = FAULTS_BACK.get(kind) or (kind[2:] if kind.startswith("E_") else kind)
    return {
        "error": {
            "code": code,
            "message": fault.get("text") or "",
            "field": field_from_b(fault.get("at")),
            "details": from_b(fault.get("info") or {}),
        }
    }


def headers_to_b(headers: dict[str, str]) -> dict[str, str]:
    """Заголовки запроса банка А → банка Б (пропуск — без слова Bearer)."""
    out: dict[str, str] = {}
    for name, value in headers.items():
        low = name.lower()
        if low == HEADER_AUTH.lower():
            out[B_HEADER_SESSION] = value[7:].strip() if value.lower().startswith("bearer ") else value
        elif low == HEADER_TRACE.lower():
            out[B_HEADER_TRACE] = value
        elif low == HEADER_IDEMPOTENCY.lower():
            out[B_HEADER_IDEMPOTENCY] = value
        elif low == HEADER_CHANNEL.lower():
            out[B_HEADER_CHANNEL] = value
        else:
            out[name] = value
    return out


def headers_from_b(headers: dict[str, str]) -> dict[str, str]:
    """Заголовки запроса банка Б → банка А. Чужого `Authorization` банк Б не принимает."""
    out: dict[str, str] = {}
    for name, value in headers.items():
        low = name.lower()
        if low == B_HEADER_SESSION.lower():
            out[HEADER_AUTH] = f"Bearer {value}"
        elif low == B_HEADER_TRACE.lower():
            out[HEADER_TRACE] = value
        elif low == B_HEADER_IDEMPOTENCY.lower():
            out[HEADER_IDEMPOTENCY] = value
        elif low == B_HEADER_CHANNEL.lower():
            out[HEADER_CHANNEL] = value
    return out

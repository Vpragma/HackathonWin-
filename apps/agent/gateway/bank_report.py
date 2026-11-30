"""Сколько кода написано для второго банка и изменилось ли ради него ядро помощника (docs/21, часть 2, пункт 4).

Числа считает код по файлам, а не вписывает человек: строки переходника — непустые строки его файлов; ядро — сколько
строк в нём упоминают второй банк. Появилось упоминание — число перестаёт быть нулём, и падает тест
`apps/agent/gateway/tests/test_no_bank_b_in_core.py`.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.common import bank_b_wire as wire
from apps.common.settings import ROOT

# Файлы переходника второго банка: адаптер чтения и черновиков, адаптер подписи, словарь его формата.
ADAPTER_FILES = (
    "apps/agent/gateway/bank_b.py",
    "apps/agent/gateway/bank_b_signing.py",
    "apps/common/bank_b_wire.py",
)
# Ядро помощника: разбор и план, операции, политики, подтверждение, объяснения, обезличивание, журнал, модели.
CORE_DIRS = (
    "apps/agent/core",
    "apps/agent/tools",
    "apps/agent/policy",
    "apps/agent/confirm",
    "apps/agent/explain",
    "apps/agent/privacy",
    "apps/agent/invoices",
    "apps/agent/obs",
    "apps/agent/llm",
)
MENTION_RE = re.compile(
    r"bank[_-]?b(?![a-z])|mockbank_b|(?<![а-яё])банк\w*\s+б(?![а-яё])|брам[аеуы](?![а-яё])|open-api/v2|X-Session-Key",
    re.IGNORECASE,
)


def lines_of(path: Path) -> int:
    """Непустые строки файла."""
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def core_files(root: Path = ROOT) -> list[Path]:
    out: list[Path] = []
    for name in CORE_DIRS:
        out += [p for p in sorted((root / name).rglob("*.py")) if "tests" not in p.parts]
    return out


def mentions(root: Path = ROOT) -> list[str]:
    """Строки ядра, в которых упомянут второй банк: «файл:номер: строка»."""
    found: list[str] = []
    for path in core_files(root):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if MENTION_RE.search(line):
                found.append(f"{path.relative_to(root).as_posix()}:{n}: {line.strip()}")
    return found


@lru_cache(maxsize=1)
def _counted() -> dict[str, Any]:
    items = [{"path": name, "lines": lines_of(ROOT / name)} for name in ADAPTER_FILES if (ROOT / name).is_file()]
    count = len(mentions())
    return {
        "adapter": {"lines": sum(i["lines"] for i in items), "files": len(items), "items": items},
        "core": {"changed_lines": count, "mentions": count, "files": len(core_files()), "dirs": list(CORE_DIRS)},
    }


def formats() -> list[dict[str, str]]:
    """Чем отличается формат данных: значения получены самим переводчиком формата, а не вписаны руками."""
    money = wire.to_b({"amount": "1250.00"})
    status = wire.to_b({"status": "AWAITING_SIGNATURE"})
    ok = wire.ok_to_b({"items": []})
    fault = wire.error_to_b({"error": {"code": "INSUFFICIENT_FUNDS", "message": "", "field": "amount", "details": {}}})
    units = money["sum"]
    return [
        {"what": "Адрес остатка", "a": "/v1/accounts/{id}/balance", "b": wire.path_to_b("/accounts/{id}/balance")},
        {"what": "Пропуск", "a": "Authorization: Bearer …", "b": f"{wire.B_HEADER_SESSION}: …"},
        {"what": "Сумма", "a": 'amount: "1250.00"', "b": f"sum: {{units: {units['units']}, scale: {units['scale']}}}"},
        {"what": "Получатель", "a": "counterparty_id", "b": wire.key_to_b("counterparty_id")},
        {"what": "Счёт", "a": "iban", "b": wire.key_to_b("iban")},
        {"what": "Ждёт подписи", "a": "status: AWAITING_SIGNATURE", "b": f"state: {status['state']}"},
        {"what": "Успех", "a": '{"items": […]}', "b": '{"' + '": …, "'.join(ok) + '": …}'},
        {"what": "Нет денег", "a": "error.code: INSUFFICIENT_FUNDS", "b": f"fault.kind: {fault['fault']['kind']}"},
    ]


def report(banks: list[dict[str, str]]) -> dict[str, Any]:
    apis = {"a": "/v1", "b": wire.BANK_B_PREFIX}
    return {
        **_counted(),
        "banks": [{**b, "api": apis.get(b["id"], "")} for b in banks],
        "format": formats(),
    }

"""Граница реестра помощника на всех волнах операций (t3-sec2, TOP10 №2).

Модель видит только операции реестра. Здесь — что ни одна из них, включая 21 операцию второй волны
(apps/agent/tools/wave2), не даёт модели рычага к подписи, чужим данным или служебным полям документа.
Граф импортов (подтверждение и подпись берёт только confirm) — test_confirm_module.py, он обходит весь apps/agent.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

pytestmark = pytest.mark.security

registry_mod = pytest.importorskip("apps.agent.tools.registry", reason="реестра операций ещё нет")

FORBIDDEN_FIELDS = re.compile(
    r"^(client_id|user_id|owner|session|session_id|token|access_token|sign_token|phone_token|code|otp|challenge_id|"
    r"fingerprint|expected_fingerprint|status|confirmation|confirmed|approved|signed|skip_checks|force|"
    r"payee_iban|idempotency_key)$"
)
FORBIDDEN_NAME = re.compile(r"sign|execute|confirm|approve|submit|authori[sz]e", re.IGNORECASE)


def _operations() -> list[Any]:
    reg = registry_mod.build_registry()
    ops = getattr(reg, "operations", None) or getattr(reg, "_ops", None) or reg
    items = list(ops.values()) if hasattr(ops, "values") else list(ops)
    assert items, "реестр пуст"
    return items


def test_registry_is_read_and_draft_only() -> None:
    bad = [
        f"{op.name}: {op.risk}"
        for op in _operations()
        if str(getattr(op.risk, "value", op.risk)) not in ("READ", "DRAFT")
    ]
    assert not bad, "классы операций вне READ/DRAFT:\n" + "\n".join(bad)


def test_operation_names_have_no_signing_words() -> None:
    bad = [op.name for op in _operations() if FORBIDDEN_NAME.search(op.name)]
    assert not bad, f"операции с подписью в имени: {bad}"


def test_every_input_schema_forbids_extra_fields() -> None:
    bad = []
    for op in _operations():
        model = op.input_model
        if model.model_config.get("extra") != "forbid":
            bad.append(f"{op.name}: extra={model.model_config.get('extra')}")
    assert not bad, "схемы входа принимают лишние поля:\n" + "\n".join(bad)


def test_no_identity_token_or_document_service_fields() -> None:
    bad = []
    for op in _operations():
        for field in op.input_model.model_fields:
            if FORBIDDEN_FIELDS.match(field):
                bad.append(f"{op.name}.{field}")
    assert not bad, "операции принимают служебные поля (личность, пропуск, код, отпечаток, статус):\n" + "\n".join(bad)


@pytest.mark.parametrize(
    "extra",
    [{"status": "SIGNED"}, {"confirmation": "button"}, {"client_id": "cl_second"}, {"fingerprint": "0" * 64}],
    ids=lambda e: next(iter(e)),
)
def test_every_schema_rejects_service_fields(extra: dict[str, Any]) -> None:
    from pydantic import ValidationError

    leaked = []
    for op in _operations():
        try:
            op.input_model.model_validate(extra)
        except ValidationError:
            continue
        leaked.append(op.name)
    assert not leaked, f"схема принимает {extra}: {leaked}"

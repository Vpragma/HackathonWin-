"""Граница безопасности реестра: только READ и DRAFT, нет подписи, нет пути к модулю подтверждения."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from apps.agent.tools.context import OpContext
from apps.agent.tools.registry import Operation, OpInput, Registry, RegistryError, build_registry, list_operations
from apps.common.bank import SIGN_METHODS
from apps.common.operations import FORBIDDEN_NAME_PARTS, RiskClass

pytestmark = pytest.mark.security

AGENT = Path(__file__).resolve().parents[2]
GUARDED_PACKAGES = ["core", "tools", "llm", "explain", "privacy", "obs"]
FORBIDDEN_IMPORTS = ("apps.agent.confirm", "apps.agent.gateway.memory_signing", "apps.agent.gateway.bank_a_signing")
FORBIDDEN_NAMES = {"SigningGateway", "MemorySigningGateway", "BankASigningGateway", "ConfirmationService"}


class Dummy(OpInput):
    pass


async def _noop(ctx, args):  # pragma: no cover
    raise AssertionError


def test_registry_has_only_read_and_draft():
    reg = build_registry()
    assert reg.operations, "реестр пуст"
    for op in reg.operations.values():
        assert op.risk in (RiskClass.READ, RiskClass.DRAFT), op.name
        assert not any(part in op.name for part in FORBIDDEN_NAME_PARTS), op.name
        assert op.name not in SIGN_METHODS
    assert set(RiskClass) == {RiskClass.READ, RiskClass.DRAFT}


@pytest.mark.parametrize(
    "name", ["sign_payment", "execute_payment", "confirm_draft", "approve", "submit_doc", "authorize_x"]
)
def test_register_refuses_signature_names(name):
    with pytest.raises(RegistryError):
        Registry().register(
            Operation(
                name=name, catalog_no=0, risk=RiskClass.READ, input_model=Dummy, handler=_noop, description_for_model=""
            )
        )


def test_register_refuses_other_risk_classes():
    for bad in ("SIGN", "EXECUTE", None):
        with pytest.raises(RegistryError):
            Registry().register(
                Operation(
                    name="x_op", catalog_no=0, risk=bad, input_model=Dummy, handler=_noop, description_for_model=""
                )  # type: ignore[arg-type]
            )


def test_inputs_forbid_extra_fields():
    for op in build_registry().operations.values():
        assert op.input_model.model_config.get("extra") == "forbid", op.name
        props = set(op.input_model.model_fields)
        assert not props & {"status", "fingerprint", "approved", "client_id", "user_id", "session", "token", "owner"}


def test_op_context_has_no_signing_capability():
    fields = set(OpContext.__dataclass_fields__)
    assert not {f for f in fields if "sign" in f or "confirm" in f or "token" in f}
    assert "gw" in fields


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names.append(module)
            names += [f"{module}.{a.name}" for a in node.names]
            names += [a.name for a in node.names]
    return names


def test_guarded_packages_never_import_signing():
    checked = 0
    for pkg in GUARDED_PACKAGES:
        for path in (AGENT / pkg).rglob("*.py"):
            if "tests" in path.parts:
                continue
            checked += 1
            for name in _imports(path):
                assert not name.startswith(FORBIDDEN_IMPORTS), f"{path}: {name}"
                assert name.split(".")[-1] not in FORBIDDEN_NAMES, f"{path}: {name}"
    assert checked >= 10


def test_list_operations_for_capabilities():
    infos = list_operations()
    names = {i.name for i in infos}
    assert {"get_balances", "search_transactions", "find_counterparty", "create_payment_draft"} <= names
    assert all(i.title for i in infos)
    assert all(i.risk in (RiskClass.READ, RiskClass.DRAFT) for i in infos)


def test_tool_specs_are_json_schemas_without_signing():
    specs = build_registry().tool_specs()
    for spec in specs:
        assert spec.input_schema.get("type") == "object"
        assert spec.input_schema.get("additionalProperties") is False
        assert "sign" not in spec.name


@pytest.mark.parametrize("evil", ["doc_x/sign?", "../../_service/reset?", "doc_x#", "doc x"])
def test_ids_from_model_cannot_carry_paths(evil):
    reg = build_registry()
    for name, field in (
        ("cancel_document", "document_id"),
        ("get_document_status", "document_id"),
        ("get_balances", "account_id"),
        ("create_payment_draft", "from_account_id"),
    ):
        op = reg.get(name)
        with pytest.raises(Exception):  # noqa: B017 — любая ошибка схемы: VALIDATION
            op.input_model.model_validate({field: evil})

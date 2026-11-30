"""scripts/new_bank_adapter.py: переходник из описания API. Проверено на банке Б (настоящая имитация, чужой формат) и на
выдуманной «песочнице организаторов» (банк-образец по описанию). Договорный набор — тот же, что у наших переходников."""

from __future__ import annotations

import importlib.util
import json
import sys
from functools import lru_cache
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from apps.agent.gateway.tests.contract_kit import AdapterCase, AdapterContract
from apps.agent.gateway.tests.sample_bank import SampleBank, live_case
from scripts import new_bank_adapter as na

ROOT = na.ROOT
SANDBOX = Path(__file__).with_name("fixtures") / "sandbox_bank.yaml"


@lru_cache(maxsize=2)
def description(name: str) -> na.Description:
    return na.Description(na.bank_b_description()) if name == "demo_b" else na.Description.load(SANDBOX)


@lru_cache(maxsize=2)
def plan(name: str) -> na.Plan:
    return na.make_plan(description(name), name)


@lru_cache(maxsize=2)
def generated(name: str) -> ModuleType:
    """Переходник из заготовки как модуль: файл — во временном каталоге, не в проекте."""
    folder = na.hw.cache_dir("tmp", "generated_gateway")
    path = folder / f"bank_{name}.py"
    path.write_text(na.render(plan(name)), encoding="utf-8", newline="\n")
    spec = importlib.util.spec_from_file_location(f"generated_gateway_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --- разбор описания ---------------------------------------------------------------------------------------------
def points(name: str) -> dict[str, str]:
    p = plan(name)
    return {m: str(p.points[m][0]) for m, how in p.coverage.items() if how == na.API and m in p.points}


def test_bank_b_is_understood_without_any_hints() -> None:
    """В описании банка Б нет ни наших имён, ни подсказок: только его адреса, поля, числа и коды."""
    raw = json.dumps(na.bank_b_description(), ensure_ascii=False)
    for word in ("operationId", "counterparty_id", "get_balance", "AWAITING_SIGNATURE", "/accounts"):
        assert word not in raw, word
    found = points("demo_b")
    assert found["get_profile"] == "GET /customer" and found["list_accounts"] == "GET /ledgers"
    assert found["get_balance"] == "GET /ledgers/{ledgerId}/rest"
    assert found["list_transactions"] == "GET /ledgers/{ledgerId}/movements"
    assert found["search_counterparties"] == "GET /beneficiaries"
    assert found["list_invoices"] == "GET /bills" and found["list_obligations"] == "GET /duties"
    assert found["precheck_payment"] == "POST /pay/dry-run"
    assert found["create_payment_draft"] == "POST /orders" and found["create_document"] == "POST /orders/prepared"
    assert found["update_draft"] == "PATCH /orders/{orderId}"
    assert found["cancel_draft"] == "POST /orders/{orderId}/revoke"
    p = plan("demo_b")
    assert (p.api.prefix, p.api.envelope, p.api.ok_flag) == ("/open-api/v2", "data", "ok")
    assert p.auth == ("X-Session-Key", "") and p.headers["KEY_HEADER"] == "X-Unique-Key"
    assert p.codes["E_NO_FUNDS"] == "INSUFFICIENT_FUNDS" and p.codes["E_DONE_BEFORE"] == "ALREADY_PROCESSED"
    assert len(p.codes) == 13 and len(set(p.codes.values())) == 13
    assert p.maps["DOCUMENT"]["status"].values["DOC_TO_SIGN"] == "AWAITING_SIGNATURE"
    assert p.bodies["PAYMENT"]["sum"][:2] == ("amount", "fixed")


def test_typical_sandbox_is_understood() -> None:
    """Другой стиль: суммы числами и копейками, страницы по номеру, остаток в самом счёте, отмена глаголом DELETE."""
    p, found = plan("sandbox"), points("sandbox")
    assert p.api.prefix == "/api/v1" and p.auth == ("Authorization", "Bearer ")
    assert found["list_transactions"] == "GET /accounts/{accountId}/transactions"
    assert found["create_payment_draft"] == "POST /payments" and found["precheck_payment"] == "POST /payments/check"
    assert found["cancel_draft"] == "DELETE /payments/{paymentId}" and found["list_obligations"] == "GET /taxes"
    assert p.coverage["get_balance"] == na.FALLBACK and p.maps["ACCOUNT"]["balance"].nested["available"].path
    assert p.maps["TRANSACTION"]["amount"].kind == "minor"
    assert p.maps["TRANSACTION"]["direction"].values == {"OUT": "debit", "IN": "credit"}
    assert p.maps["DOCUMENT"]["status"].values["COMPLETED"] == "EXECUTED"
    assert p.bodies["PAYMENT"]["clientRequestId"][0] == "idempotency_key" and "idempotency" not in p.gap_codes
    assert p.codes == {
        "NO_FUNDS": "INSUFFICIENT_FUNDS", "VALIDATION_ERROR": "INVALID_REQUISITES", "NOT_FOUND": "NOT_FOUND",
        "FORBIDDEN": "ACCESS_DENIED", "CONFLICT": "ALREADY_PROCESSED", "LIMIT": "LIMIT_EXCEEDED",
        "INTERNAL_ERROR": "BANK_UNAVAILABLE",
    }  # fmt: skip


def test_what_is_missing_is_said_plainly() -> None:
    text = na.report(plan("sandbox"))
    assert "Чего не хватает и что сверить" in text
    assert "create_document: заявки, переводы между счетами, выплаты и депозит создать нечем" in text
    assert "list_invoices: счетов на оплату в API нет" in text
    assert "не сказано, какой счёт основной" in text
    assert "GET /loyalty/points" in text.split("нет пары")[1]  # новая точка — кандидат в новые операции
    assert "create_deposit_order" in text.split("Операции без данных")[1]
    code = na.render(plan("sandbox"))
    assert 'raise not_in_api("create_document")' in code and "GAPS: tuple[str, ...]" in code


@pytest.mark.security
@pytest.mark.parametrize("name", ["demo_b", "sandbox"])
def test_signing_points_never_get_into_the_adapter(name: str) -> None:
    """Точки подписи и исполнения перечислены отдельно и в коде переходника не встречаются ни разу."""
    p = plan(name)
    signing = [str(x) for x in p.api.signing]
    assert signing and not set(signing) & {str(v[0]) for v in p.points.values()}
    code = na.render(p)
    for word in ("/confirm", "/sign", "/execute", "/send-code", "/acknowledge", "signing"):
        assert word not in code.split("GAPS: tuple")[0], word
    assert "в переходник НЕ входят" in na.report(p)


@pytest.mark.security
def test_execution_is_not_taken_even_when_nothing_else_fits() -> None:
    """Описание, где создать платёж можно только «исполнением»: заготовка его не берёт, а пишет, чего не хватает."""
    schema = {"type": "object", "properties": {"amount": {"type": "number"}, "counterpartyId": {"type": "string"}}}
    reply = {"200": {"content": {"application/json": {"schema": schema}}}}
    body = {"content": {"application/json": {"schema": schema}}}
    api = na.Description({"openapi": "3.0.0", "info": {"title": "т"}, "paths": {
        "/payments/execute": {"post": {"requestBody": body, "responses": reply}},
        "/payments": {"post": {"operationId": "signAndSendPayment", "requestBody": body, "responses": reply}},
        "/transfers/{id}/approve": {"post": {"responses": reply}},
    }})  # fmt: skip
    p = na.make_plan(api, "only_execute")
    assert p.coverage["create_payment_draft"] == na.ABSENT and len(api.signing) == 3
    assert any("создать черновик платежа нечем" in g for g in p.gaps)


def test_swagger_2_is_read_too() -> None:
    raw = {
        "swagger": "2.0", "info": {"title": "Старое описание"}, "basePath": "/api",
        "securityDefinitions": {"key": {"type": "apiKey", "in": "header", "name": "X-Token"}},
        "paths": {
            "/accounts": {"get": {"responses": {"200": {"schema": {"type": "array", "items": {
                "$ref": "#/definitions/Acc"}}}}}},
            "/payments": {"post": {"parameters": [{"in": "body", "name": "b", "schema": {"$ref": "#/definitions/Pay"}}],
                                   "responses": {"201": {"schema": {"$ref": "#/definitions/Pay"}}}}},
        },
        "definitions": {
            "Acc": {"type": "object", "properties": {"id": {"type": "string"}, "iban": {"type": "string"},
                                                     "currency": {"type": "string"}, "name": {"type": "string"}}},
            "Pay": {"type": "object", "properties": {"id": {"type": "string"}, "amount": {"type": "number"},
                                                     "recipientId": {"type": "string"}, "state": {"type": "string"}}},
        },
    }  # fmt: skip
    p = na.make_plan(na.Description(raw), "old")
    assert p.api.prefix == "/api" and p.auth == ("X-Token", "")
    assert p.coverage["list_accounts"] == na.API
    assert p.bodies["PAYMENT"]["amount"][0] == "amount" and p.bodies["PAYMENT"]["recipientId"][0] == "counterparty_id"
    assert "idempotency" in p.gap_codes and any("ключа идемпотентности" in g for g in p.gaps)


def test_not_a_description_is_explained(tmp_path: Path, capsys) -> None:
    path = tmp_path / "notes.json"
    path.write_text('{"hello": "world"}', encoding="utf-8")
    assert na.main(["show", "--file", str(path)]) == 1
    out = capsys.readouterr().out
    assert "это не описание API" in out and out.strip().endswith("ADAPTER=FAIL")


def test_files_are_created_once_and_removed(tmp_path: Path) -> None:
    (tmp_path / na.TEST_DIR).mkdir(parents=True)
    made, files = na.create("sandbox", description("sandbox"), tmp_path)
    assert made.cls == "BankSandboxGateway" and all((tmp_path / f).is_file() for f in files)
    with pytest.raises(na.SpecError, match="уже есть"):
        na.create("sandbox", description("sandbox"), tmp_path)
    with pytest.raises(na.SpecError, match="латиницей"):
        na.create("Банк", description("sandbox"), tmp_path)
    assert sorted(na.remove("sandbox", tmp_path)) == sorted(files)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    with pytest.raises(na.SpecError, match="заготовкой, нет"):
        na.remove("a", ROOT)  # bank_a.py сделан не заготовкой — не трогаем
    assert (ROOT / na.GATEWAY_DIR / "bank_a.py").is_file()


def test_generated_code_passes_the_linter(tmp_path: Path) -> None:
    import subprocess

    for name in ("demo_b", "sandbox"):
        generated(name)
        path = na.hw.cache_dir("tmp", "generated_gateway") / f"bank_{name}.py"
        args = ["ruff", "check", "--no-force-exclude", "--config", str(ROOT / "pyproject.toml"), str(path)]
        done = subprocess.run([sys.executable, "-m", *args], capture_output=True, timeout=60, check=False)
        assert done.returncode == 0, done.stdout.decode("utf-8", errors="replace")


def test_live_api_is_taken_from_the_environment(monkeypatch) -> None:
    for name in ("HW_ADAPTER_URL", "HW_ADAPTER_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert live_case("x", object) is None
    monkeypatch.setenv("HW_ADAPTER_URL", "http://127.0.0.1:9/")
    monkeypatch.setenv("HW_ADAPTER_TOKEN", "t")
    case = live_case("x", object)
    assert case is not None and case.base_url == "http://127.0.0.1:9" and case.stateful


# --- договорный набор на переходниках из заготовки ------------------------------------------------------------------
@lru_cache(maxsize=1)
def bank_b() -> tuple:
    from fastapi.testclient import TestClient

    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings
    from apps.mockbank_b.app import create_app

    app = create_app(load_settings(), FixedClock("2026-11-25T10:00:00+03:00"), db_path=":memory:", service_key="k",
                     processing_delay_ms=0)  # fmt: skip
    service = TestClient(app)
    main = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    return app, main, service.post("/v1/auth/demo-login", json={"profile": "second"}).json()


class TestGeneratedForBankB(AdapterContract):
    """Переходник, который заготовка сделала по описанию банка Б, — против настоящей имитации банка Б."""

    @pytest.fixture
    def case(self) -> AdapterCase:
        app, main, second = bank_b()
        return AdapterCase(
            "demo_b", make=generated("demo_b").BankDemoBGateway, transport=lambda: httpx.ASGITransport(app=app),
            token=main["access_token"], other_token=second["access_token"], sign_token=main["sign_token"],
        )  # fmt: skip


class TestGeneratedForSandbox(AdapterContract):
    """Переходник к «песочнице организаторов»: сервера нет, отвечает банк-образец по описанию."""

    @pytest.fixture
    def case(self) -> AdapterCase:
        module = generated("sandbox")
        sample = SampleBank(description("sandbox").raw, module, module.BankSandboxGateway)
        return AdapterCase("sandbox", make=module.BankSandboxGateway, transport=lambda: sample, token="sample-pass",
                           stateful=False)  # fmt: skip


@pytest.mark.slow
@pytest.mark.timeout(1500)
def test_demo_creates_checks_and_removes(capsys) -> None:
    assert na.demo(), capsys.readouterr().out
    out = capsys.readouterr().out
    assert "создана → проверена → убрана" in out and "[FAIL]" not in out

"""scripts/new_bank_adapter.py: переходник из описания API. Проверено на банке Б (настоящая имитация, чужой формат) и на
выдуманной «песочнице организаторов» (банк-образец по описанию). Договорный набор — тот же, что у наших переходников."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import sys
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from apps.agent.gateway.tests.contract_kit import AdapterCase, AdapterContract
from apps.agent.gateway.tests.sample_bank import SampleBank, live_case
from apps.common.bank import BankError, BankErrorCode, DocStatus, PaymentDraftInput
from scripts import new_bank_adapter as na

ROOT = na.ROOT
SANDBOX = Path(__file__).with_name("fixtures") / "sandbox_bank.yaml"
KOPECKS = Path(__file__).with_name("fixtures") / "kopeck_bank.yaml"


@lru_cache(maxsize=3)
def description(name: str) -> na.Description:
    if name == "demo_b":
        return na.Description(na.bank_b_description())
    return na.Description.load(KOPECKS if name == "kopecks" else SANDBOX)


@lru_cache(maxsize=3)
def plan(name: str) -> na.Plan:
    return na.make_plan(description(name), name)


@lru_cache(maxsize=3)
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


def test_drill_banks_have_no_repeated_keys_in_tables() -> None:
    """Учение 2: «feeKop» стоял в словаре ERRORS дважды, и `check` краснел на линтере. Описания — из самих учений."""
    specs = sorted((na.ROOT / "work" / "drill").glob("*/openapi.yaml"))
    assert specs, "описаний учений нет"
    for spec in specs:
        text = na.render(na.make_plan(na.Description.load(spec), "drill"))
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Dict):
                keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
                assert len(keys) == len(set(keys)), (spec.parent.name, sorted(k for k in keys if keys.count(k) > 1))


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

    for name in ("demo_b", "sandbox", "kopecks"):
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


# --- банк с копейками, страницами и подписью под чужими именами (учения 30.11.2026) ----------------------------------
def test_waiting_for_a_code_is_not_accepted_by_the_bank() -> None:
    """«PIN_SENT» — человек ещё не подписал. Прочитать это как «принят банком» значит соврать о деньгах."""
    values = plan("kopecks").maps["DOCUMENT"]["status"].values
    for raw in ("PIN_SENT", "OTP_REQUIRED", "WAITING_CONFIRMATION"):
        assert values[raw] == "AWAITING_SIGNATURE", raw
    assert (values["ENDORSED"], values["IN_PROCESS"], values["SETTLED"]) == ("SIGNED", "ACCEPTED", "EXECUTED")
    assert (values["DECLINED"], values["WITHDRAWN"], values["DRAFT"]) == ("REJECTED", "CANCELLED", "DRAFT")
    assert "NOT_SENT" not in values, "«не отправлен» — не «отправлен»: человек допишет сам"
    assert any("NOT_SENT" in g for g in plan("kopecks").gaps)


@pytest.mark.parametrize(
    ("raw", "waits"),
    [("PIN_SENT", True), ("codeRequested", True), ("awaiting-signature", True), ("PIN", True), ("PIN_CONFIRMED", False),
     ("SENT", False), ("SIGNED", False), ("PENDING", False), ("SMS_EXPIRED", False)],
)  # fmt: skip
def test_what_waits_for_a_human(raw: str, waits: bool) -> None:
    assert na.waits_for_human(raw) is waits


def test_guessed_status_is_said_aloud() -> None:
    values, lost = na.value_map("status.document", [s.value for s in DocStatus], ["PAYMENT_EXECUTED", "UNPAID", "X9"])
    assert values == {"PAYMENT_EXECUTED": "EXECUTED"} and lost == ["UNPAID", "X9"]
    assert not na.exact_value("status.document", "PAYMENT_EXECUTED", "EXECUTED")
    assert na.exact_value("status.document", "SETTLED", "EXECUTED")


def test_amount_is_what_the_payee_gets_not_the_total_with_the_fee() -> None:
    p = plan("kopecks")
    doc = p.maps["DOCUMENT"]
    assert (doc["amount"].path, doc["amount"].kind) == ("valueKop", "minor") and doc["fee"].path == "feeKop"
    assert p.bodies["PAYMENT"]["valueKop"][:2] == ("amount", "minor")
    assert p.bodies["PAYMENT"]["fromLedgerId"][0] == "from_account_id"
    assert p.bodies["PAYMENT"]["payeeId"][0] == "counterparty_id"


def test_only_a_total_is_taken_with_a_warning() -> None:
    raw = json.loads(json.dumps(description("kopecks").raw))
    fields = raw["components"]["schemas"]["Payment"]["properties"]
    del fields["valueKop"]
    fields["totalKop"] = fields.pop("grossTotalKop")
    got = na.make_plan(na.Description(raw), "total")
    assert got.maps["DOCUMENT"]["amount"].path == "totalKop"
    assert any("похоже на сумму с комиссией" in g for g in got.gaps)


@pytest.mark.security
def test_signing_under_other_names_stays_outside_the_adapter() -> None:
    """/pin, /endorsement — слова подписи; /release — слово чужое, но пускает только пропуском подписи."""
    signing = {str(p) for p in plan("kopecks").api.signing}
    assert signing == {f"POST /payments/{{paymentId}}/{x}" for x in ("pin", "endorsement", "release")}
    code = na.render(plan("kopecks"))
    assert not any(x in code for x in ("/pin", "/endorsement", "/release", "X-Owner-Pass"))
    assert points("kopecks")["cancel_draft"] == "POST /payments/{paymentId}/withdrawal"
    assert points("kopecks")["get_document"] == "GET /payments/{paymentId}", "чтение двумя пропусками — не подпись"


def test_unknown_paging_is_shouted_about() -> None:
    loud = [g for g in plan("kopecks").gaps if "постраничность" in g]
    assert len(loud) == 1 and loud[0].startswith("ГЛАВНОЕ") and "/payees" in loud[0]


def test_code_meanings_are_read_from_the_description() -> None:
    codes = plan("kopecks").codes
    assert codes["E-11"] == "ACCESS_DENIED" and codes["E-12"] == "INSUFFICIENT_FUNDS"
    assert codes["E-15"] == "SIGNATURE_INVALID" and codes["E-16"] == "ALREADY_PROCESSED"
    assert codes["E-13"] == "LIMIT_EXCEEDED" and codes["E-14"] == "DUPLICATE_SUSPECTED" and "E-99" not in codes


class Sluch:
    """Маленький банк по этому описанию: 60 операций страницами по 40, 30 платежей по 25, ошибки problem+json."""

    def __init__(self) -> None:
        self.asked: list[httpx.URL] = []
        self.bodies: list[dict] = []
        self.moves = [{"id": f"m{i}", "happenedAt": f"2026-10-{1 + i % 28:02d}T21:30:00Z", "ccy": "BYN",
                       "side": "IN" if i % 2 else "OUT", "sumKop": 100 + i, "payeeName": "ООО «Ольха»",
                       "details": "Оплата"} for i in range(60)]  # fmt: skip
        self.payments = [self.payment(i) for i in range(30)]

    @staticmethod
    def payment(i: int, value: int = 64050) -> dict:
        return {"id": f"{i}-aa", "paymentNo": 500 + i, "state": "PIN_SENT", "fromLedgerId": "L/1", "payeeId": "77",
                "valueKop": value, "feeKop": 97, "grossTotalKop": value + 97, "ccy": "BYN", "details": "Мука",
                "createdMoment": "2026-11-20T10:00:00+03:00"}  # fmt: skip

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url)
        path, q = request.url.path.removeprefix("/partner/v1"), request.url.params
        if path.endswith("/movements"):
            start = int(q.get("skip", 0))
            rows = self.moves[start : start + int(q.get("take", 10))]
            return httpx.Response(200, json={"rows": rows, "total": len(self.moves)})
        if path == "/payments" and request.method == "POST":
            body = json.loads(request.content)
            self.bodies.append(body)
            if body["valueKop"] > 500_000:
                problem = {"type": "urn:x", "title": "Нельзя", "status": 422, "code": "E-12", "field": "valueKop",
                           "availableKop": 731845, "requiredKop": 901350, "feeKop": 1350, "hint": "ждём"}  # fmt: skip
                return httpx.Response(422, json=problem, headers={"content-type": "application/problem+json"})
            return httpx.Response(201, json=self.payment(31, body["valueKop"]))
        if path == "/payments":
            start = int(q.get("pageIndex", 0)) * int(q.get("perPage", 10))
            rows = self.payments[start : start + int(q.get("perPage", 10))]
            return httpx.Response(200, json={"rows": rows, "pagesTotal": 2})
        if path == "/ledgers":
            rows = [{"id": "L/1", "title": "Счёт", "accountNumber": "BY20XUCB30130000000100010001", "ccy": "BYN",
                     "state": "OPEN"}]  # fmt: skip
            return httpx.Response(200, json={"rows": rows, "pagesTotal": 1})
        return httpx.Response(404, json={"code": "E-99", "title": "нет"})


def ask(bank: Sluch, what) -> object:  # noqa: ANN001
    async def run() -> object:
        async with httpx.AsyncClient(transport=httpx.MockTransport(bank), base_url="https://sluch.example") as client:
            return await what(generated("kopecks").BankKopecksGateway(client, "pass"))

    return asyncio.run(run())


def test_every_page_is_read_by_number_and_by_shift() -> None:
    bank = Sluch()
    docs = ask(bank, lambda gw: gw.list_documents(limit=100))
    assert len(docs) == 30 and [u.params["pageIndex"] for u in bank.asked] == ["0", "1"]
    assert all(u.params["perPage"] == "25" for u in bank.asked), "страница — самая большая, какую разрешает банк"
    bank.asked.clear()
    rows = ask(bank, lambda gw: gw.list_transactions("L/1", date(2026, 10, 1), date(2026, 10, 31), limit=500))
    assert len({t.id for t in rows}) == 60 and [u.params["skip"] for u in bank.asked] == ["0", "40"]
    assert docs[0].status is DocStatus.AWAITING_SIGNATURE and docs[0].amount == Decimal("640.50")
    assert docs[0].fee == Decimal("0.97")


def test_time_is_asked_with_the_zone() -> None:
    bank = Sluch()
    ask(bank, lambda gw: gw.list_transactions("L/1", date(2026, 10, 5), date(2026, 10, 6)))
    asked = bank.asked[0].params
    assert asked["fromDateTime"] == "2026-10-05T00:00:00+03:00"
    assert asked["toDateTime"].startswith("2026-10-06T23:59:59")
    assert asked["toDateTime"].endswith("+03:00") and "/ledgers/L%2F1/" in str(bank.asked[0])


def test_draft_is_sent_in_kopecks_and_problem_details_come_back_in_money() -> None:
    bank = Sluch()
    draft = PaymentDraftInput(from_account_id="L/1", counterparty_id="77", amount=Decimal("640.50"), purpose="Мука")
    doc = ask(bank, lambda gw: gw.create_payment_draft(draft, idempotency_key="k1"))
    assert bank.bodies[0] == {"fromLedgerId": "L/1", "payeeId": "77", "valueKop": 64050, "ccy": "BYN",
                              "details": "Мука"}  # fmt: skip
    assert doc.amount == Decimal("640.50")
    big = draft.model_copy(update={"amount": Decimal("9000.00")})
    with pytest.raises(BankError) as err:
        ask(bank, lambda gw: gw.create_payment_draft(big, idempotency_key="k2"))
    assert err.value.code is BankErrorCode.INSUFFICIENT_FUNDS and err.value.field == "amount"
    d = err.value.details
    assert (d["available"], d["required"], d["fee"]) == ("7318.45", "9013.50", "13.50")
    assert "type" not in d and "title" not in d and "status" not in d


@pytest.mark.parametrize("told", [None, 40])
def test_bank_that_ignores_the_page_number_does_not_loop(told: int | None) -> None:
    """Одна и та же страница на каждый номер: не крутимся. Банк сам сказал, что страниц больше, — это не весь список."""
    bank = Sluch()
    bank.payments = bank.payments[:25]

    def same(request: httpx.Request) -> httpx.Response:
        bank.asked.append(request.url)
        return httpx.Response(200, json={"rows": bank.payments, **({"pagesTotal": told} if told else {})})

    if told is None:
        assert len(ask(same, lambda gw: gw.list_documents(limit=1000))) == 25  # type: ignore[arg-type]
    else:
        with pytest.raises(BankError) as err:
            ask(same, lambda gw: gw.list_documents(limit=1000))  # type: ignore[arg-type]
        assert err.value.details.get("reason") == "too_many_pages"
    assert len(bank.asked) == 2


def test_endless_list_is_an_error_not_a_wrong_total() -> None:
    n = iter(range(10**6))

    def endless(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"rows": [Sluch.payment(next(n))], "pagesTotal": 10**6})

    with pytest.raises(BankError) as err:
        ask(endless, lambda gw: gw.list_documents(limit=1000))  # type: ignore[arg-type]
    assert err.value.details.get("reason") == "too_many_pages"


class TestKopecks(AdapterContract):
    """Договорный набор на переходнике банка с копейками: образец отвечает строго по описанию."""

    @pytest.fixture
    def case(self) -> AdapterCase:
        module = generated("kopecks")
        bank = SampleBank(description("kopecks").raw, module, module.BankKopecksGateway)
        return AdapterCase("kopecks", make=module.BankKopecksGateway, transport=lambda: bank, token="sample-pass",
                           stateful=False)  # fmt: skip

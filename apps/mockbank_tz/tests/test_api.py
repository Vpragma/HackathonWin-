"""Имитация API банка из ТЗ отвечает по описанию организаторов: семь запросов, коды ответов, формат ошибок.

Данные — файлы организаторов (`work/tz/data/`); нет файлов — тесты пропускаются.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank_tz.app import available, create_app

pytestmark = pytest.mark.skipif(not available(), reason="нет данных организаторов (work/tz/data)")

MAIN, POOR, CHEM = 2000000020, 2000000022, 2000000030
ACC_1, ACC_2 = "BY02BPSB30121962750139330010", "BY03BPSB30121692710539330020"
KEY = "svc-key"


class Bank:
    def __init__(self, delay_ms: int = 0) -> None:
        self.clock = FixedClock("2026-12-01T10:00:00+03:00")
        self.app = create_app(load_settings(), self.clock, service_key=KEY, processing_delay_ms=delay_ms)
        self.http = TestClient(self.app)
        self.tokens: dict[int, dict[str, Any]] = {}

    def login(self, client_id: int = MAIN) -> dict[str, Any]:
        if client_id not in self.tokens:
            r = self.http.post("/internal/v1/login", json={"clientId": client_id})
            assert r.status_code == 200, r.text
            self.tokens[client_id] = r.json()
        return self.tokens[client_id]

    def head(self, client_id: int = MAIN, *, which: str = "accessToken", key: bool = False) -> dict[str, str]:
        out = {"Authorization": f"Bearer {self.login(client_id)[which]}", "X-Request-ID": str(uuid.uuid4())}
        if key:
            out["X-Idempotency-Key"] = str(uuid.uuid4())
        return out

    def get(self, path: str, client_id: int = MAIN, **params: Any):  # noqa: ANN201
        return self.http.get("/api/v1" + path, headers=self.head(client_id), params=params or None)

    def draft(self, client_id: int = MAIN) -> int:
        body = {
            "docType": "PAYDOCBY",
            "serviceType": "MOBILE_CLIENT",
            "customerCreatorId": self.login(client_id)["userId"],
        }
        r = self.http.post(f"/api/v1/clients/{client_id}/documents", json=body, headers=self.head(client_id, key=True))
        assert r.status_code == 201, r.text
        assert r.headers["location"] == f"/api/v1/clients/{client_id}/documents/{r.json()['id']}"
        return r.json()["id"]

    def fill(self, doc_id: int, attrs: dict[str, str | None], client_id: int = MAIN, **extra: Any):  # noqa: ANN201
        body = {"attributes": [{"enumName": k, "value": v} for k, v in attrs.items()], **extra}
        return self.http.patch(
            f"/api/v1/clients/{client_id}/documents/{doc_id}", json=body, headers=self.head(client_id)
        )

    def code(self, doc_id: int, client_id: int = MAIN) -> str:
        r = self.http.post(
            f"/internal/v1/clients/{client_id}/documents/{doc_id}/otp", headers=self.head(client_id, which="signToken")
        )
        assert r.status_code == 200, r.text
        box = self.http.get("/internal/v1/phone/messages", headers=self.head(client_id, which="phoneToken")).json()
        return box[-1]["code"]

    def sign(self, doc_id: int, code: str, client_id: int = MAIN, which: str = "signToken"):  # noqa: ANN201
        body = {"signerId": self.login(client_id)["userId"], "signType": "OTP_SMS", "signature": code}
        return self.http.post(f"/api/v1/clients/{client_id}/documents/{doc_id}/sign", json=body,
                              headers=self.head(client_id, which=which, key=True))  # fmt: skip


FULL = {
    "COMMON_COLUMNS_CUSTOMER_ACCOUNT": ACC_2,
    "COMMON_COLUMNS_AMOUNT": "1950.00",
    "PAYMENT_PURPOSE": "Аванс по договору",
    "COMMON_COLUMNS_CONTRAGENT": "ООО Бета",
    "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER": "200000102",
    "COMMON_COLUMNS_CONTRAGENT_ACCOUNT": "BY02BPSB30121962750118273645",
    "COMMON_COLUMNS_CONTRAGENT_BANK_BIC": "BPSBBY2X",
}


@pytest.fixture
def bank() -> Bank:
    return Bank()


def test_client_and_errors(bank):
    r = bank.get(f"/clients/{MAIN}")
    assert r.status_code == 200 and r.json()["accounts"] == [ACC_1, ACC_2] and r.json()["unp"] == "791006979"
    assert r.headers["x-request-id"]
    other = bank.get(f"/clients/{CHEM}")
    assert other.status_code == 403
    assert set(other.json()) == {"timestamp", "status", "error", "message", "path"}
    assert other.json()["path"] == f"/api/v1/clients/{CHEM}" and other.json()["error"] == "Forbidden"
    assert bank.get("/clients/abc").status_code == 400
    assert bank.get("/clients/2000000099").status_code == 404
    assert bank.http.get(f"/api/v1/clients/{MAIN}", headers={"X-Request-ID": str(uuid.uuid4())}).status_code == 401
    no_trace = {"Authorization": bank.head()["Authorization"]}
    assert bank.http.get(f"/api/v1/clients/{MAIN}", headers=no_trace).status_code == 400


def test_balance_two_decimals_and_error_shape(bank):
    r = bank.get(f"/accounts/{ACC_1}/balance")
    assert r.json() == {"accountNumber": ACC_1, "clientId": MAIN, "currency": {"code": "933", "alphaCode": "BYN"},
                        "balance": "24950.00"}  # fmt: skip
    assert bank.get(f"/accounts/{ACC_2}/balance").json()["balance"] == "19830.00"
    bad = bank.get("/accounts/BY00/balance")
    assert bad.status_code == 400 and set(bad.json()) == {"timestamp", "requestId", "error"}
    missing = bank.get("/accounts/BY99BPSB30121962750139339999/balance")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"
    # счёт другого клиента — отказ, а не «не найден»
    assert bank.get("/accounts/BY02BPSB30121962750139330011/balance").status_code == 403
    # ловушка данных: остаток клиента 2000000022 записан на счёт, которого нет в его списке счетов
    assert bank.get("/accounts/BY02BPSB30121962750139330011/balance", POOR).json()["balance"] == "18.00"


def test_counterparties_search(bank):
    names = [c["name"] for c in bank.get(f"/clients/{MAIN}/counterparties").json()]
    assert names == ["ООО Альфа", "ООО Бета", "ООО Гамма"]
    assert [c["counterparty_id"] for c in bank.get(f"/clients/{MAIN}/counterparties", name="альф").json()] == ["CP-001"]
    assert bank.get(f"/clients/{MAIN}/counterparties", unp="200000102").json()[0]["name"] == "ООО Бета"
    assert bank.get(f"/clients/{MAIN}/counterparties", name="Омега").json() == []
    # у контрагента два счёта под одним номером — обе строки, как в данных
    astra = bank.get(f"/clients/{CHEM}/counterparties", CHEM, name="АСТРА").json()
    assert len(astra) == 2 and {c["counterparty_id"] for c in astra} == {"CP-007"}


def test_documents_filters_and_pages(bank):
    rows = bank.get(f"/clients/{MAIN}/documents").json()
    assert len(rows) == 6 and all(d["docType"] == "PAYDOCBY" and d["status"]["id"] == 17041 for d in rows)
    assert len(bank.get(f"/clients/{MAIN}/documents", limit=2, offset=4).json()) == 2
    assert bank.get(f"/clients/{MAIN}/documents", limit=2, offset=6).json() == []
    assert bank.get(f"/clients/{MAIN}/documents", statusId=17020).json() == []
    assert bank.get(f"/clients/{MAIN}/documents", dateFrom="2026-12-01").json() == []
    assert len(bank.get(f"/clients/{MAIN}/documents", dateFrom="2026-11-01", dateTo="2026-11-30").json()) == 6
    assert bank.get(f"/clients/{MAIN}/documents", dateFrom="вчера").status_code == 400
    assert bank.get(f"/clients/{MAIN}/documents", limit=101).status_code == 400
    assert bank.get("/clients/2000000023/documents", 2000000023).json() == []


def test_draft_fill_sign_execute(bank):
    doc_id = bank.draft()
    part = bank.fill(doc_id, {"COMMON_COLUMNS_AMOUNT": "1950.00"})
    assert part.status_code == 200 and part.json()["status"]["name"] == "Черновик"
    assert "получатель" in part.json()["status"]["businessDescription"]
    ready = bank.fill(doc_id, FULL).json()
    assert ready["status"]["id"] == 17010 and ready["status"]["name"] == "Готов к подписанию"
    attrs = {a["enumName"]: a["value"] for a in ready["attributes"]}
    assert attrs["COMMON_COLUMNS_CUSTOMER_UNP"] == "791006979" and attrs["COMMON_COLUMNS_DOC_DATE"] == "01.12.2026"
    assert attrs["COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE"] == "933"
    # подпись: только пропуском подписи и только верным кодом
    code = bank.code(doc_id)
    assert bank.sign(doc_id, code, which="accessToken").status_code == 403
    wrong = bank.sign(doc_id, "000000" if code != "000000" else "111111")
    assert wrong.status_code == 422 and "Неверный код" in wrong.json()["message"]
    done = bank.sign(doc_id, code)
    assert done.status_code == 200 and done.json()["status"] == {
        "id": 17020, "name": "Принят банком", "businessDescription": None, "iconName": "InProgress",
        "statusColor": "#2B7DE9"}  # fmt: skip
    assert any(a["enumName"] == "COMMON_COLUMNS_DATE_RECEIVED" for a in done.json()["attributes"])
    assert bank.sign(doc_id, code).status_code == 409  # уже подписан
    assert bank.fill(doc_id, {"COMMON_COLUMNS_AMOUNT": "1.00"}).status_code == 409
    # исполнение — следующим обращением: остаток уменьшился на сумму платежа
    last = bank.get(f"/clients/{MAIN}/documents", statusId=17041).json()[-1]
    assert last["id"] == doc_id and last["status"]["name"] == "Исполнен"
    assert bank.get(f"/accounts/{ACC_2}/balance").json()["balance"] == "17880.00"


def test_fill_validation(bank):
    doc_id = bank.draft()
    assert bank.fill(doc_id, {"COMMON_COLUMNS_AMOUNT": "-500.00"}).status_code == 422
    assert bank.fill(doc_id, {"COMMON_COLUMNS_AMOUNT": "0"}).status_code == 422
    assert bank.fill(doc_id, {"COMMON_COLUMNS_CONTRAGENT_ACCOUNT": "BY00"}).status_code == 422
    assert bank.fill(doc_id, {"COMMON_COLUMNS_CUSTOMER_ACCOUNT": "BY02BPSB30121962750139330011"}).status_code == 422
    assert bank.fill(doc_id, {"COMMON_COLUMNS_DATE_RECEIVED": "01.12.2026 10:00:00"}).status_code == 400
    assert bank.fill(doc_id, {"НЕТ_ТАКОГО": "1"}).status_code == 400
    twice = {
        "attributes": [{"enumName": "PAYMENT_PURPOSE", "value": "а"}, {"enumName": "PAYMENT_PURPOSE", "value": "б"}]
    }
    assert (
        bank.http.patch(f"/api/v1/clients/{MAIN}/documents/{doc_id}", json=twice, headers=bank.head()).status_code
        == 400
    )
    assert bank.fill(999, {"PAYMENT_PURPOSE": "а"}).status_code == 404
    # исполненный документ из данных править нельзя, а в избранное добавить можно
    old = bank.get(f"/clients/{MAIN}/documents").json()[0]["id"]
    conflict = bank.fill(old, {"PAYMENT_PURPOSE": "а"})
    assert conflict.status_code == 409 and "Исполнен" in conflict.json()["message"]
    before = [d["id"] for d in bank.get(f"/clients/{MAIN}/documents", isFavorite="true").json()]
    assert old not in before  # в данных избранные уже есть: 20095193 и 20095196
    assert bank.fill(old, {}, isFavorite=True).json()["isFavorite"] is True
    assert [d["id"] for d in bank.get(f"/clients/{MAIN}/documents", isFavorite="true").json()] == [old, *before]


def test_changed_draft_needs_a_new_code(bank):
    doc_id = bank.draft()
    bank.fill(doc_id, FULL)
    code = bank.code(doc_id)
    bank.fill(doc_id, {"COMMON_COLUMNS_AMOUNT": "9999.00"})
    refused = bank.sign(doc_id, code)
    assert refused.status_code == 422 and "не запрашивался" in refused.json()["message"]


def test_create_is_idempotent(bank):
    head = bank.head(key=True)
    body = {"docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT", "customerCreatorId": bank.login()["userId"]}
    first = bank.http.post(f"/api/v1/clients/{MAIN}/documents", json=body, headers=head)
    again = bank.http.post(f"/api/v1/clients/{MAIN}/documents", json=body, headers=head)
    assert first.json() == again.json()
    other = bank.http.post(
        f"/api/v1/clients/{MAIN}/documents", json={**body, "serviceType": "INTERNET_CLIENT"}, headers=head
    )
    assert other.status_code == 409
    assert bank.http.post(f"/api/v1/clients/{MAIN}/documents", json=body, headers=bank.head()).status_code == 400
    assert bank.http.post(f"/api/v1/clients/{MAIN}/documents", json={**body, "docType": "X"},
                          headers=bank.head(key=True)).status_code == 400  # fmt: skip


def test_no_money_means_rejected(bank):
    doc_id = bank.draft(POOR)
    attrs = {
        **FULL,
        "COMMON_COLUMNS_CUSTOMER_ACCOUNT": "BY02BPSB30121962750139330011",
        "COMMON_COLUMNS_AMOUNT": "920.40",
    }
    assert bank.fill(doc_id, attrs, POOR).json()["status"]["id"] == 17010
    assert bank.sign(doc_id, bank.code(doc_id, POOR), POOR).status_code == 200
    last = bank.get(f"/clients/{POOR}/documents", POOR).json()[-1]
    assert last["status"]["name"] == "Отклонен" and "Недостаточно средств" in last["status"]["businessDescription"]
    assert bank.get("/accounts/BY02BPSB30121962750139330011/balance", POOR).json()["balance"] == "18.00"


def test_faults_for_the_jury_and_request_log(bank):
    svc = {"X-Service-Key": KEY}
    assert bank.http.get("/_service/faults").status_code == 404
    assert bank.http.put("/_service/faults/documents", json={"mode": "500", "count": 1}, headers=svc).status_code == 200
    broken = bank.get(f"/clients/{MAIN}/documents")
    assert broken.status_code == 500 and broken.json()["error"] == "Internal Server Error"
    assert bank.get(f"/clients/{MAIN}/documents").status_code == 200  # сбой «на один запрос» выключился сам
    bank.http.put("/_service/faults/documents", json={"mode": "empty"}, headers=svc)
    assert bank.get(f"/clients/{MAIN}/documents").json() == []
    bank.http.put("/_service/faults/documents", json={"mode": "off"}, headers=svc)
    bank.http.put("/_service/faults/balance", json={"mode": "500"}, headers=svc)
    down = bank.get(f"/accounts/{ACC_1}/balance")
    assert down.status_code == 502 and down.json()["error"]["code"] == "ABS_UNAVAILABLE"
    log = bank.http.get("/_service/requests", headers=svc).json()
    assert {"at", "method", "path", "requestId", "status", "ms"} <= set(log[-1])
    assert log[-1]["status"] == 502 and log[-1]["path"].endswith("/balance")
    assert bank.http.post("/_service/reset", headers=svc).json()["clients"] == 10
    assert bank.get(f"/accounts/{ACC_1}/balance").status_code == 200


def test_client_switches_faults_for_himself_only(bank):
    """Переключатели сбоев на экране приложения: сбой действует на запросы этого клиента, соседу не мешает, служебного
    ключа не требует и сам выключается через десять минут."""
    me, other = bank.head(), bank.head(2000000021)
    assert bank.http.get("/internal/v1/faults", headers=me).json()["faults"] == {}
    on = bank.http.put("/internal/v1/faults/documents", json={"mode": "500"}, headers=me)
    assert on.status_code == 200 and on.json()["faults"]["documents"]["mode"] == "500"
    assert bank.http.get(f"/api/v1/clients/{MAIN}/documents", headers=me).status_code == 500
    assert bank.http.get("/api/v1/clients/2000000021/documents", headers=other).status_code == 200
    assert bank.http.get("/internal/v1/faults", headers=other).json()["faults"] == {}
    bank.http.put("/internal/v1/faults/documents", json={"mode": "empty"}, headers=me)
    assert bank.http.get(f"/api/v1/clients/{MAIN}/documents", headers=me).json() == []
    assert bank.http.put("/internal/v1/faults/nothing", json={"mode": "500"}, headers=me).status_code == 400
    assert bank.http.put("/internal/v1/faults/documents", json={"mode": "boom"}, headers=me).status_code == 400
    bank.clock.advance(minutes=11)
    assert bank.http.get("/internal/v1/faults", headers=bank.head()).json()["faults"] == {}
    assert bank.http.get(f"/api/v1/clients/{MAIN}/documents", headers=bank.head()).status_code == 200
    bank.http.put("/internal/v1/faults/balance", json={"mode": "500"}, headers=bank.head())
    bank.http.put("/internal/v1/faults/balance", json={"mode": "off"}, headers=bank.head())
    assert bank.http.get("/internal/v1/faults", headers=bank.head()).json()["faults"] == {}


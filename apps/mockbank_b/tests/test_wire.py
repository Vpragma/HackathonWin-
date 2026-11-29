"""Формат банка Б: словарь не пересекается с банком А, перевод обратим на каждом маршруте чтения, ошибки и
закрытые разделы отвечают в формате банка Б."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common import bank_b_wire as wire
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank.overlays import BANK_B_MAIN_BYN
from apps.mockbank_b.app import create_app

NOW = "2026-11-25T10:00:00+03:00"
KEY = "bank-b-test-key"


@pytest.fixture
def bank() -> TestClient:
    return TestClient(create_app(load_settings(), FixedClock(NOW), db_path=":memory:", service_key=KEY,
                                 processing_delay_ms=0))  # fmt: skip


@pytest.fixture
def login(bank: TestClient) -> dict[str, str]:
    r = bank.post("/v1/auth/demo-login", json={"profile": "main"})
    assert r.status_code == 200, r.text
    return r.json()


def a(bank: TestClient, token: str, path: str, **params: Any) -> Any:
    """Тот же банк Б, внутренний маршрут интернет-банка (язык общего контракта)."""
    r = bank.get("/v1" + path, params=params, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, (path, r.text)
    return r.json()


def b(bank: TestClient, token: str, path: str, **params: Any) -> Any:
    """Маршрут для партнёров: адрес, параметры и пропуск — в формате банка Б."""
    r = bank.get(wire.path_to_b(path), params=wire.params_to_b(params), headers={wire.B_HEADER_SESSION: token})
    assert r.status_code == 200, (path, r.text)
    body = r.json()
    assert body["ok"] is True
    return body["data"]


# --- словарь --------------------------------------------------------------------------------------------------
def _vocabulary() -> tuple[set[str], set[str]]:
    spec = create_bank_a(load_settings(), FixedClock(NOW), db_path=":memory:", service_key=KEY).openapi()
    names: set[str] = set()
    segments: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                names.update(props)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(spec)
    for path, item in spec["paths"].items():
        if not path.startswith("/v1/"):
            continue
        segments.update(s for s in path.split("/")[2:] if s and not s.startswith("{"))
        for op in item.values():
            names.update(p["name"] for p in op.get("parameters", []) if p["in"] == "query")
    return names, segments


def test_field_names_of_bank_b_never_collide_with_bank_a() -> None:
    names, segments = _vocabulary()
    assert len(names) > 200 and len(segments) > 40
    assert not set(wire.KEYS.values()) & names, "имя банка Б совпало с именем поля банка А: перевод необратим"
    assert not {"ok", "data", "fault", "units", "scale"} & (names - {"ok"}), "служебные слова конверта заняты"
    translated = {name: wire.key_to_b(name) for name in names}
    assert len(set(translated.values())) == len(names), "два поля банка А получили одно имя в банке Б"
    for name, theirs in translated.items():
        assert wire.key_from_b(theirs) == name
    assert not set(wire.SEGMENTS.values()) & segments
    for seg in segments:
        assert wire.SEGMENTS_BACK.get(wire.SEGMENTS.get(seg, seg), seg) == seg
    assert set(wire.SEGMENTS) <= segments, "в словаре адресов есть раздел, которого у банка нет"


def test_format_is_really_different() -> None:
    doc = {
        "id": "doc_1",
        "amount": "1250.00",
        "status": "AWAITING_SIGNATURE",
        "counterparty": {"unp": "991234567"},
        "from_account_id": "acc_1",
        "status_history": [{"status": "DRAFT", "at": "2026-11-25T10:00:00+03:00"}],
    }
    theirs = wire.to_b(doc)
    assert theirs == {
        "id": "doc_1",
        "sum": {"units": 125000, "scale": 2},
        "state": "DOC_TO_SIGN",
        "beneficiary": {"taxId": "991234567"},
        "debitLedgerId": "acc_1",
        "statusHistory": [{"state": "DOC_NEW", "at": "2026-11-25T10:00:00+03:00"}],
    }
    assert wire.from_b(theirs) == doc
    assert wire.path_to_b("/accounts/acc_1/balance") == "/open-api/v2/ledgers/acc_1/rest"
    assert wire.path_from_b("/open-api/v2/orders/doc_1/confirm-code") == "/documents/doc_1/signature-code"
    assert wire.path_from_b("/v1/accounts") is None


@pytest.mark.parametrize(
    "text",
    ["0.00", "0.01", "-0.50", "1250.00", "99999999999999999999.99", "3.2500", "13.5", "-17.123456", "1.0"],
)
def test_decimals_survive_the_round_trip_exactly(text: str) -> None:
    theirs = wire.to_b(text)
    assert isinstance(theirs, dict) and set(theirs) == {"units", "scale"} and isinstance(theirs["units"], int)
    assert wire.from_b(theirs) == text


@pytest.mark.parametrize("text", ["-0.00", "007.50", "1.", ".5", "1,50", "20.11.2026", "BY20 XPUS 3012", "12", ""])
def test_not_numbers_stay_text(text: str) -> None:
    assert wire.to_b(text) == text and wire.from_b(text) == text


def test_error_round_trip_keeps_code_field_and_details() -> None:
    ours = {"error": {"code": "INSUFFICIENT_FUNDS", "message": "Не хватает денег", "field": "amount",
                      "details": {"available": "4870.40", "shortfall": "129.60", "account_id": "acc_1"}}}  # fmt: skip
    theirs = wire.error_to_b(ours)
    assert theirs["ok"] is False and theirs["fault"]["kind"] == "E_NO_FUNDS" and theirs["fault"]["at"] == "sum"
    assert theirs["fault"]["info"]["freeRest"] == {"units": 487040, "scale": 2}
    assert wire.error_from_b(theirs) == ours
    assert wire.error_from_b({"error": {"code": "NOT_FOUND"}}) is None  # тело банка А — не ошибка банка Б
    assert wire.error_from_b("502 Bad Gateway") is None


# --- сервис ---------------------------------------------------------------------------------------------------
def test_bank_b_has_its_own_money(bank: TestClient, login: dict[str, str]) -> None:
    accounts = a(bank, login["access_token"], "/accounts")["items"]
    main = next(acc for acc in accounts if acc["currency"] == "BYN" and acc.get("is_default"))
    balance = a(bank, login["access_token"], f"/accounts/{main['id']}/balance")
    assert balance["balance"] == f"{BANK_B_MAIN_BYN:.2f}" != "4870.40"


def test_every_read_route_answers_in_bank_b_format_and_translates_back(bank: TestClient,
                                                                         login: dict[str, str]) -> None:  # fmt: skip
    token = login["access_token"]
    acc = a(bank, token, "/accounts")["items"][0]["id"]
    doc = a(bank, token, "/documents")["items"][0]["id"]
    cp = a(bank, token, "/counterparties", q="Ковал")["items"][0]["counterparty"]["id"]
    inv = a(bank, token, "/invoices")["items"][0]["id"]
    loan = a(bank, token, "/loans")["items"][0]["id"]
    period = {"date_from": "2026-09-01", "date_to": "2026-11-25"}
    routes: list[tuple[str, dict[str, Any]]] = [
        ("/client", {}),
        ("/accounts", {}),
        (f"/accounts/{acc}/balance", {}),
        (f"/accounts/{acc}/transactions", {**period, "limit": 100}),
        (f"/accounts/{acc}/statement", period),
        (f"/accounts/{acc}/statement-report", period),
        ("/counterparties", {"q": "Белмебель"}),
        (f"/counterparties/{cp}", {}),
        ("/invoices", {}),
        (f"/invoices/{inv}", {}),
        ("/obligations", period | {"date_to": "2027-02-01"}),
        ("/tariffs", {}),
        ("/limits", {"account_id": acc}),
        ("/fx-rates", {}),
        ("/documents", {"limit": 100}),
        ("/documents", {"status": "DRAFT"}),
        (f"/documents/{doc}", {}),
        ("/cards", {}),
        ("/employees", {}),
        ("/templates", {}),
        ("/schedules", {}),
        ("/deposit-offers", {}),
        ("/deposits", {}),
        ("/credit-offers", {}),
        ("/acquiring/summary", period),
        ("/analytics/spending", period),
        ("/analytics/trends", {}),
        ("/analytics/monthly", {}),
        ("/analytics/cashback", {}),
        ("/analytics/savings", {}),
        ("/loans", {}),
        (f"/loans/{loan}/early-repayment", {"amount": "1000.00", "mode": "reduce_term"}),
        (f"/loans/{loan}/full-repayment", {}),
        ("/card-products", {}),
        ("/tariff-plans", {}),
    ]
    differs = 0
    for path, params in routes:
        ours = a(bank, token, path, **params)
        theirs = b(bank, token, path, **params)
        assert wire.from_b(theirs) == ours, path
        differs += theirs != ours
    assert differs >= len(routes) - 2, "формат банка Б должен отличаться почти на каждом маршруте"
    drafts = b(bank, token, "/documents", status="DRAFT")
    assert drafts["rows"] and all(row["state"] == "DOC_NEW" for row in drafts["rows"])
    assert "items" not in drafts and all(isinstance(row["sum"]["units"], int) for row in drafts["rows"])


def test_partner_api_takes_only_its_own_session_header(bank: TestClient, login: dict[str, str]) -> None:
    token = login["access_token"]
    path = wire.path_to_b("/accounts")
    r = bank.get(path, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code in (401, 403) and r.json()["fault"]["kind"] == "E_FORBIDDEN", r.text
    assert bank.get(path).status_code in (401, 403)
    assert bank.get(path, headers={wire.B_HEADER_SESSION: "not-a-session"}).status_code in (401, 403)
    assert bank.get(path, headers={wire.B_HEADER_SESSION: token}).status_code == 200


def test_errors_and_closed_sections_answer_as_bank_b(bank: TestClient, login: dict[str, str]) -> None:
    token = login["access_token"]
    r = bank.get(wire.path_to_b("/documents/doc_нет"), headers={wire.B_HEADER_SESSION: token})
    assert r.status_code == 404
    assert r.json()["ok"] is False and r.json()["fault"]["kind"] == "E_NO_SUCH" and "error" not in r.json()
    # вход человека, его «телефон» и служебные точки в API для партнёров не выставлены
    for method, path in (("post", "/auth/demo-login"), ("get", "/phone/messages"), ("post", "/_service/reset")):
        closed = getattr(bank, method)(wire.BANK_B_PREFIX + path, headers={wire.B_HEADER_SESSION: token})
        assert closed.status_code == 404 and closed.json()["fault"]["kind"] == "E_NO_SUCH", (path, closed.text)
    bad = bank.post(wire.path_to_b("/documents"), content=b"{not json", headers={wire.B_HEADER_SESSION: token})
    assert bad.status_code == 422 and bad.json()["fault"]["kind"] == "E_BAD_DETAILS"


def test_draft_created_through_partner_api_is_the_same_document_inside(bank: TestClient,
                                                                        login: dict[str, str]) -> None:  # fmt: skip
    token = login["access_token"]
    acc = a(bank, token, "/accounts")["items"][0]["id"]
    cp = a(bank, token, "/counterparties", q="Ковал")["items"][0]["counterparty"]["id"]
    ours = {"from_account_id": acc, "counterparty_id": cp, "amount": "150.00", "currency": "BYN",
            "purpose": "Оплата аренды за ноябрь 2026, без НДС"}  # fmt: skip
    r = bank.post(wire.path_to_b("/documents"), json=wire.to_b(ours),
                  headers={wire.B_HEADER_SESSION: token, wire.B_HEADER_IDEMPOTENCY: "k-1",
                           wire.B_HEADER_CHANNEL: "agent"})  # fmt: skip
    assert r.status_code == 201, r.text
    theirs = r.json()["data"]
    assert theirs["state"] == "DOC_NEW" and theirs["sum"] == {"units": 15000, "scale": 2}
    inside = a(bank, token, f"/documents/{theirs['id']}")
    assert inside == wire.from_b(theirs) and inside["status"] == "DRAFT" and inside["created_via"] == "agent"
    # тот же ключ — тот же документ, а не второй
    again = bank.post(wire.path_to_b("/documents"), json=wire.to_b(ours),
                      headers={wire.B_HEADER_SESSION: token, wire.B_HEADER_IDEMPOTENCY: "k-1"})  # fmt: skip
    assert again.json()["data"]["id"] == theirs["id"]

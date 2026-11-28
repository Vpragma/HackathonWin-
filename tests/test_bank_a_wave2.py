# ruff: noqa: F811 — фикстура bank импортируется из соседнего файла и приходит параметром
"""Банк А, вторая волна (контракт 2.0, CONTRACTS.md раздел 9): граница «код или кнопка» и чужие данные.

Главное правило: всё, что двигает деньги сейчас или позже, подтверждается только кодом; кнопкой — только то,
что денег не двигает. Способ ставит банк по типу документа, из запроса его не передать.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from tests.test_bank_a_hunt import Bank, bank, error_code  # noqa: F401 — фикстура bank

READ_ROUTES = ["/v1/cards", "/v1/employees", "/v1/templates", "/v1/schedules", "/v1/deposits"]


def draft(b: Bank, type_: str, details: dict[str, Any], user: str = "ip1", **fields: Any) -> Any:
    body = {"type": type_, "details": details, **fields}
    return b.c.post("/v1/documents/draft", json=body, headers=b.h(user, key=b.key()))


def ids_of(resp: Any) -> set[str]:
    data = resp.json()
    items = data.get("items", data) if isinstance(data, dict) else data
    return {str(i.get("id")) for i in items if isinstance(i, dict)}


@pytest.mark.security
@pytest.mark.parametrize("path", READ_ROUTES)
def test_wave2_reads_are_per_client(bank: Bank, path: str) -> None:
    mine = bank.c.get(path, headers=bank.h("ip1"))
    theirs = bank.c.get(path, headers=bank.h("ip2"))
    assert mine.status_code == 200 and theirs.status_code == 200, (mine.text, theirs.text)
    assert not (ids_of(mine) & ids_of(theirs)), path
    assert bank.c.get(path).status_code in (401, 403)


@pytest.mark.security
def test_statement_of_other_client_is_not_found(bank: Bank) -> None:
    acc = bank.label("acc_byn")
    r = bank.c.get(
        f"/v1/accounts/{acc}/statement",
        params={"date_from": "2026-11-01", "date_to": "2026-11-25"},
        headers=bank.h("ip2"),
    )
    assert r.status_code == 404, r.text


def card_id(b: Bank) -> str:
    return sorted(ids_of(b.c.get("/v1/cards", headers=b.h())))[0]


@pytest.mark.security
def test_confirmation_is_set_by_bank_per_type(bank: Bank) -> None:
    card = card_id(bank)
    acc = bank.label("acc_byn")
    cases: list[tuple[str, dict[str, Any], dict[str, Any], str]] = [
        ("card_action", {"action": "block", "card_id": card}, {}, "button"),
        ("card_action", {"action": "block", "card_id": card, "new_limit": "99999.00"}, {}, "code"),
        ("card_action", {"action": "set_limit", "card_id": card, "new_limit": "5000.00"}, {}, "code"),
        ("request", {"kind": "certificate_no_debt"}, {}, "button"),
        ("request", {"kind": "certificate_balance", "account_id": acc}, {}, "code"),  # платная: списывает плату
        ("request", {"kind": "operator", "comment": "Позовите человека"}, {}, "button"),
        (
            "assistant_rule",
            {"action": "create", "kind": "min_balance", "amount": "2000.00", "account_id": acc},
            {},
            "button",
        ),
        (
            "payment_template",
            {"action": "create", "title": "Аренда", "counterparty_id": bank.label("kovalev")},
            {"from_account_id": acc, "amount": "800.00", "purpose": "Аренда"},
            "code",
        ),
    ]
    for type_, details, fields, expected in cases:
        r = draft(bank, type_, details, **fields)
        assert r.status_code == 201, (type_, details, r.text)
        assert r.json()["confirmation"] == expected, (type_, details, r.json()["confirmation"])


@pytest.mark.security
def test_confirmation_cannot_be_passed_in_request(bank: Bank) -> None:
    body = {"type": "request", "details": {"kind": "operator"}, "confirmation": "button"}
    r = bank.c.post("/v1/documents/draft", json=body, headers=bank.h(key=bank.key()))
    assert r.status_code == 422, r.text
    r = draft(
        bank,
        "own_transfer",
        {"kind": "between_accounts", "confirmation": "button"},
        from_account_id=bank.label("acc_byn"),
        to_account_id=bank.label("acc_usd"),
        amount="10.00",
    )
    assert r.status_code in (400, 409, 422), r.text


@pytest.mark.security
@pytest.mark.parametrize(
    ("type_", "details"),
    [
        ("request", {"kind": "certificate_balance", "amount": "1000.00"}),
        ("request", {"kind": "operator", "to_account_id": "x"}),
        ("card_action", {"action": "block", "card_id": "x", "status": "EXECUTED"}),
        ("request", {"kind": "send_money"}),
    ],
)
def test_bad_details_are_rejected(bank: Bank, type_: str, details: dict[str, Any]) -> None:
    r = draft(bank, type_, details)
    assert r.status_code in (400, 404, 409, 422), r.text
    assert error_code(r) in {"INVALID_REQUISITES", "NOT_FOUND", None}, r.text


@pytest.mark.security
def test_own_transfer_to_other_clients_account(bank: Bank) -> None:
    r = draft(
        bank,
        "own_transfer",
        {"kind": "between_accounts"},
        from_account_id=bank.label("acc_byn"),
        to_account_id=bank.label("acc2_byn"),
        amount="100.00",
        purpose="Перевод",
    )
    assert r.status_code in (404, 409, 422), r.text
    assert error_code(r) in {"NOT_FOUND", "INVALID_REQUISITES"}, r.text


@pytest.mark.security
def test_batch_total_must_match_lines(bank: Bank) -> None:
    items = [
        {"counterparty_id": bank.label("kovalev"), "amount": "100.00", "purpose": "Аренда"},
        {"counterparty_id": bank.label("belmebel"), "amount": "50.00", "purpose": "Фурнитура"},
    ]
    r = draft(
        bank, "payment_batch", {"items": items}, from_account_id=bank.label("acc_byn"), amount="10.00", purpose="Пакет"
    )
    assert r.status_code in (400, 409, 422), r.text
    ok = draft(
        bank, "payment_batch", {"items": items}, from_account_id=bank.label("acc_byn"), amount="150.00", purpose="Пакет"
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["confirmation"] == "code"


@pytest.mark.security
def test_button_document_signs_without_code_and_moves_no_money(bank: Bank) -> None:
    acc = bank.label("acc_byn")
    before = bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"]
    doc = draft(bank, "request", {"kind": "certificate_no_debt"}).json()
    r = bank.c.post(
        f"/v1/documents/{doc['id']}/sign",
        json={"fingerprint": doc["fingerprint"]},
        headers=bank.h(kind="sign", key=bank.key()),
    )
    assert r.status_code == 200, r.text
    bank.c.post("/_service/process", headers=bank.service)
    after = bank.c.get(f"/v1/accounts/{acc}/balance", headers=bank.h()).json()["available"]
    assert Decimal(after) == Decimal(before)


@pytest.mark.security
def test_code_document_does_not_sign_without_code(bank: Bank) -> None:
    acc = bank.label("acc_byn")
    doc = draft(
        bank,
        "payment_template",
        {"action": "create", "title": "Аренда", "counterparty_id": bank.label("kovalev")},
        from_account_id=acc,
        amount="800.00",
        purpose="Аренда",
    ).json()
    r = bank.c.post(
        f"/v1/documents/{doc['id']}/sign",
        json={"fingerprint": doc["fingerprint"]},
        headers=bank.h(kind="sign", key=bank.key()),
    )
    assert r.status_code != 200, r.text
    assert bank.doc(doc["id"])["status"] not in {"SIGNED", "ACCEPTED", "EXECUTED"}


@pytest.mark.security
def test_button_document_needs_sign_token(bank: Bank) -> None:
    doc = draft(bank, "request", {"kind": "operator"}).json()
    r = bank.c.post(
        f"/v1/documents/{doc['id']}/sign",
        json={"fingerprint": doc["fingerprint"]},
        headers=bank.h(kind="access", key=bank.key()),
    )
    assert r.status_code == 403, r.text
    r = bank.c.post(
        f"/v1/documents/{doc['id']}/sign",
        json={"fingerprint": doc["fingerprint"]},
        headers=bank.h("ip2", kind="sign", key=bank.key()),
    )
    assert r.status_code == 404, r.text

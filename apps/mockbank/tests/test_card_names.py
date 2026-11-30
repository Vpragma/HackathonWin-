"""Карта: что делаем и с какой картой — в названии документа, в SMS и в Telegram (круг 3 проверяющих, А13).

«Действие с картой № 12», «Распоряжение по карте № 26110015», «новый дневной лимит по карте **** 6157» без суммы — подписывали
вслепую. Один и тот же код у обоих банков.
"""

# ruff: noqa: E501  — длинные строки: названия

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import TEST_SERVICE_KEY, load_settings
from apps.mockbank.app import create_app


@pytest.fixture(params=["a", "b"])
def bank(request, tmp_path):
    clock = FixedClock("2026-12-01T10:00:00+03:00")
    settings = load_settings(HW_DATA_DIR=str(tmp_path))
    app = create_app(settings, clock, db_path=":memory:", today=clock.today(), service_key=TEST_SERVICE_KEY, variant=request.param)
    with TestClient(app) as client:
        client.who = client.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        client.core = app.state.core
        yield client


def head(bank, name="access_token"):
    return {"Authorization": f"Bearer {bank.who[name]}"}


def card(bank) -> dict:
    items = bank.get("/v1/cards", headers=head(bank)).json()["items"]
    return next(c for c in items if c["status"] == "active")


def draft(bank, **details) -> dict:
    r = bank.post("/v1/documents/draft", json={"type": "card_action", "details": details}, headers={**head(bank), "Idempotency-Key": f"k{len(details)}{details['action']}"})
    assert r.status_code == 201, r.text
    return r.json()


def sms(bank, doc: dict) -> str:
    r = bank.post(f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": doc["fingerprint"]}, headers={**head(bank, "sign_token"), "Idempotency-Key": "code1"})
    assert r.status_code in (200, 201), r.text
    items = bank.get("/v1/phone/messages", headers=head(bank, "phone_token")).json()["items"]
    return items[-1]["text"].replace("\u00a0", " ")


def test_limit_names_the_card_and_the_sum_everywhere(bank):
    c = card(bank)
    last4 = c["masked_number"][-4:]
    doc = draft(bank, action="set_limit", card_id=c["id"], new_limit="500.00")
    title = doc["title"].replace("\u00a0", " ")
    assert title == f"Лимит карты •• {last4}: 500,00 BYN в день"
    assert doc["details"]["card"] == f"•• {last4}"
    said = sms(bank, doc)
    assert "500,00 BYN" in said and last4 in said and "лимит" in said
    tg = bank.core.telegram_text(next(d for d in bank.core.data.documents if d.id == doc["id"]), "123456").replace("\u00a0", " ")
    assert "500,00 BYN" in tg and f"•• {last4}" in tg


def test_block_and_unblock_are_not_mixed_up(bank):
    c = card(bank)
    last4 = c["masked_number"][-4:]
    doc = draft(bank, action="block", card_id=c["id"])
    assert doc["title"] == f"Блокировка карты •• {last4}"
    raw = next(d for d in bank.core.data.documents if d.id == doc["id"])
    raw.details = {**raw.details, "action": "unblock"}
    assert bank.core.shown_title(raw) == f"Разблокировка карты •• {last4}"


def test_list_and_one_document_say_the_same(bank):
    doc = draft(bank, action="block", card_id=card(bank)["id"])
    listed = next(d for d in bank.get("/v1/documents", params={"limit": 200}, headers=head(bank)).json()["items"] if d["id"] == doc["id"])
    assert listed["title"] == doc["title"] == bank.get(f"/v1/documents/{doc['id']}", headers=head(bank)).json()["title"]


def test_what_is_shown_does_not_change_the_fingerprint(bank):
    """Подпись к карте — для глаз: отпечаток считается по тем же полям, что и раньше."""
    doc = draft(bank, action="block", card_id=card(bank)["id"])
    raw = next(d for d in bank.core.data.documents if d.id == doc["id"])
    assert "card" not in raw.details and bank.core.fingerprint(raw) == doc["fingerprint"]


def test_other_documents_keep_their_names(bank):
    for doc in bank.get("/v1/documents", params={"limit": 200}, headers=head(bank)).json()["items"]:
        if doc["type"] != "card_action":
            assert doc["title"] == bank.core.doc_title(doc["type"])


# --- состояние документов для пульта (А33) ----------------------------------------------------------------------------------------
@pytest.mark.security
def test_document_states_need_the_service_key_and_carry_no_personal_data(bank):
    doc = draft(bank, action="block", card_id=card(bank)["id"])
    body = {"ids": [doc["id"], "doc_нет"]}
    assert bank.post("/_service/documents/status", json=body).status_code in (401, 403, 404)
    assert bank.post("/_service/documents/status", json=body, headers=head(bank)).status_code in (401, 403, 404)
    got = bank.post("/_service/documents/status", json=body, headers={"X-Service-Key": TEST_SERVICE_KEY}).json()["items"]
    assert [set(x) for x in got] == [{"id", "number", "status", "at"}]
    assert (got[0]["id"], got[0]["number"], got[0]["status"]) == (doc["id"], doc["number"], "DRAFT")
    bank.post(f"/v1/documents/{doc['id']}/cancel", headers={**head(bank), "Idempotency-Key": "c1"})
    got = bank.post("/_service/documents/status", json=body, headers={"X-Service-Key": TEST_SERVICE_KEY}).json()["items"]
    assert got[0]["status"] == "CANCELLED"

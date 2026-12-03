"""Пульт спрашивает состояние документа у настоящего банка: по сети, со служебным ключом (круг 3 проверяющих, А33).

В остальных тестах пульта банк подставной. Здесь — весь путь: помощник → служебная точка банка → пульт, для обоих банков.
"""

# ruff: noqa: E501  — длинные строки: фразы людей

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.bank import BankServicePoint
from apps.agent.admin.tests.test_admin import Desk
from apps.agent.app import create_app as create_agent
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b

KEY = "служебный-ключ-для-теста".encode().hex()


@pytest.fixture
def stand(tmp_path):
    """Помощник с двумя настоящими банками и пультом. Второй банк подключён к пульту, как на сайте."""
    clock = FixedClock("2026-12-01T10:00:00+03:00")
    data = load_settings(HW_DATA_DIR=str(tmp_path / "banks"))
    banks = {k: create(data, clock, db_path=":memory:", service_key=KEY, processing_delay_ms=0) for k, create in (("a", create_bank_a), ("b", create_bank_b))}
    settings = load_settings(
        HW_DATA_DIR=str(tmp_path / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://a.test", AGENT_BANK_B_URL="http://b.test", HW_BANK_SERVICE_KEY=KEY
    )
    transports = {k: httpx.ASGITransport(app=app) for k, app in banks.items()}
    app = create_agent(settings, clock, bank_transport=transports["a"], bank_b_transport=transports["b"], read_backoff_s=(0,))
    with TestClient(app) as client:
        app.state.admin.other_banks.append(BankServicePoint("http://b.test", KEY, transports["b"]))
        yield SimpleNamespace(client=client, app=app, banks={k: TestClient(b) for k, b in banks.items()})


def ask(stand, bank: str, who: dict, text: str, sid: str | None = None) -> dict:
    head = {"Authorization": f"Bearer {who['access_token']}", **({"X-Bank": "b"} if bank == "b" else {})}
    r = stand.client.post("/v1/chat", json={"message": text, **({"session_id": sid} if sid else {})}, headers=head)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("bank", ["a", "b"])
def test_console_says_what_the_bank_says(stand, bank):
    """Клиент отменил документ в самом банке, мимо помощника — пульт говорит «отменён», а не «ждёт подписи»."""
    who = stand.banks[bank].post("/v1/auth/demo-login", json={"profile": "main"}).json()
    answer = ask(stand, bank, who, "поставь лимит по карте 500 в день")
    assert answer["pending_action"], answer["summary"]
    document = answer["pending_action"]["document_id"]
    analyst = Desk(stand, "st_analyst")
    (before,) = analyst.get(f"/turns/{answer['trace_id']}")["documents"]
    assert (before["status"], before["status_text"]) == ("DRAFT", "черновик")
    head = {"Authorization": f"Bearer {who['access_token']}", "Idempotency-Key": "c1"}
    assert stand.banks[bank].post(f"/v1/documents/{document}/cancel", headers=head).status_code == 200
    (after,) = analyst.get(f"/turns/{answer['trace_id']}")["documents"]
    assert (after["status"], after["status_text"]) == ("CANCELLED", "отменён")


def test_operator_sees_the_state_in_the_handoff(stand):
    who = stand.banks["a"].post("/v1/auth/demo-login", json={"profile": "main"}).json()
    answer = ask(stand, "a", who, "поставь лимит по карте 500 в день")
    ask(stand, "a", who, "позови сотрудника банка", answer["session_id"])
    operator = Desk(stand, "st_operator")
    for h in stand.app.state.admin.handoffs.items():  # клиент раскрыл данные сотруднику (03.12): без согласия имена и документы — метками
        h.revealed = True
    item = operator.get("/handoffs")["items"][0]
    (doc,) = operator.get(f"/handoffs/{item['id']}")["documents"]
    assert doc["number"] == answer["pending_action"]["document_number"] and doc["status"] == "DRAFT"


@pytest.mark.security
def test_overview_says_how_much_money_left_without_a_signature(stand):
    """«Денег ушло без подписи» — из документов обоих банков (пробное жюри 01.12): вписанный мимо подписи виден сразу."""
    analyst = Desk(stand, "st_analyst")
    cores = {k: b.app.state.core for k, b in stand.banks.items()}
    done = {k: [d for d in c.data.documents if d.status in ("SIGNED", "ACCEPTED", "EXECUTED")] for k, c in cores.items()}
    total = sum(map(len, done.values()))
    assert all(done.values()) and analyst.get("/overview")["signatures"] == {"executed": total, "unsigned_out": 0, "silent": 0}
    for n, (k, core) in enumerate(cores.items(), 1):
        doc = done[k][0]
        core.add("documents", type(doc)(**{**doc.__dict__, "id": f"doc_forged_{k}", "signed_at": None, "signed_fingerprint": None}))
        assert analyst.get("/overview")["signatures"] == {"executed": total + n, "unsigned_out": n, "silent": 0}


@pytest.mark.security
def test_overview_has_no_zero_when_the_bank_is_silent(stand):
    """Банк не ответил — числа нет: «0» без данных банка был бы неправдой. Промолчал один из двух — это сказано рядом."""
    analyst = Desk(stand, "st_analyst")
    admin = stand.app.state.admin
    admin.bank = BankServicePoint("http://a.test", "чужой".encode().hex(), httpx.ASGITransport(app=stand.banks["a"].app))
    one = analyst.get("/overview")["signatures"]
    assert one["silent"] == 1 and one["unsigned_out"] == 0 and one["executed"] > 0
    admin.other_banks.clear()
    assert analyst.get("/overview")["signatures"] is None


@pytest.mark.security
def test_without_the_key_the_console_knows_nothing_and_says_so(stand):
    """Ключа нет или он чужой — банк не отвечает, пульт ничего не выдумывает."""
    who = stand.banks["a"].post("/v1/auth/demo-login", json={"profile": "main"}).json()
    answer = ask(stand, "a", who, "поставь лимит по карте 500 в день")
    analyst = Desk(stand, "st_analyst")
    stand.app.state.admin.other_banks.clear()
    for key in (None, "чужой".encode().hex()):
        stand.app.state.admin.bank = BankServicePoint("http://a.test", key, httpx.ASGITransport(app=stand.banks["a"].app))
        (doc,) = analyst.get(f"/turns/{answer['trace_id']}")["documents"]
        assert doc["status"] == "" and doc["status_text"] == "" and doc["signed_at"] is None

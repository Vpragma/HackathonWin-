"""Напоминания, сквозной путь (операция 33): поставил в чате → подтвердил кнопкой в банке → вижу в списке →
в день напоминания оно появляется в «Сводке дня». Живая связка: банк А по HTTP, помощник, заглушка модели."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app as create_agent
from apps.agent.llm.stub import StubProvider
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank

NOW = "2026-11-25T10:00:00+03:00"


@dataclass
class Stand:
    bank: TestClient
    agent: TestClient
    login: dict[str, Any]
    clock: FixedClock

    def auth(self, kind: str = "access") -> dict[str, str]:
        return {"Authorization": f"Bearer {self.login[kind + '_token']}"}

    def chat(self, text: str) -> dict[str, Any]:
        r = self.agent.post("/v1/chat", json={"message": text}, headers=self.auth())
        assert r.status_code == 200, r.text
        return r.json()

    def press(self, document_id: str) -> dict[str, Any]:
        """Человек нажал кнопку подтверждения в интернет-банке."""
        doc = self.bank.get(f"/v1/documents/{document_id}", headers=self.auth()).json()
        r = self.bank.post(
            f"/v1/documents/{document_id}/sign",
            json={"fingerprint": doc["fingerprint"]},
            headers={**self.auth("sign"), "Idempotency-Key": "rem-" + uuid.uuid4().hex},
        )
        assert r.status_code == 200, r.text
        self.bank.post("/_service/process", headers={"X-Service-Key": "k"})
        return self.bank.get(f"/v1/documents/{document_id}", headers=self.auth()).json()


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    os.environ["HW_TESTING"] = "1"
    clock = FixedClock(NOW)
    bank_app = create_bank(load_settings(HW_DATA_DIR=str(tmp_path / "bank")), clock, db_path=":memory:",
                           service_key="k", processing_delay_ms=0)  # fmt: skip
    settings = load_settings(
        HW_DATA_DIR=str(tmp_path / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://bank.test"
    )
    agent_app = create_agent(settings, clock, provider=StubProvider(), bank_transport=httpx.ASGITransport(app=bank_app),
                             read_backoff_s=(0,))  # fmt: skip
    with TestClient(bank_app) as bank, TestClient(agent_app) as agent:
        login = bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        yield Stand(bank, agent, login, clock)


def test_reminder_from_chat_to_digest(stand: Stand) -> None:
    reply = stand.chat("Напомни завтра позвонить бухгалтеру")
    assert reply["kind"] == "confirmation_required", reply["summary"]
    action = reply["pending_action"]
    assert action["confirmation"] == "button"
    assert "Напомню 26.11.2026: позвонить бухгалтеру" in reply["summary"]

    # пока человек не подтвердил — напоминания нет
    assert "Напоминаний нет" in stand.chat("Какие у меня напоминания?")["summary"]

    done = stand.press(action["document_id"])
    assert done["status"] == "EXECUTED" and done["details"]["active"] is True
    listed = stand.chat("Какие у меня напоминания?")
    assert listed["kind"] == "answer" and "26.11.2026: позвонить бухгалтеру" in listed["summary"]

    # сегодня напоминать рано — в сводке его нет; завтра — есть
    assert "позвонить бухгалтеру" not in stand.chat("Есть что важное на сегодня?")["summary"]
    stand.clock.advance(days=1)
    stand.login = stand.bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    tomorrow = stand.chat("Есть что важное на сегодня?")
    assert "Напоминание: позвонить бухгалтеру." in tomorrow["summary"]


def test_reminder_about_tax_from_catalog_phrase(stand: Stand) -> None:
    reply = stand.chat("Напомни за три дня до налога")
    assert reply["kind"] == "confirmation_required" and reply["pending_action"]["confirmation"] == "button"
    assert "Подоходный налог" in reply["summary"] and "из календаря обязательных платежей" in reply["summary"]
    doc = stand.bank.get(f"/v1/documents/{reply['pending_action']['document_id']}", headers=stand.auth()).json()
    assert doc["type"] == "assistant_reminder" and doc["details"]["days_before"] == 3


@pytest.mark.security
def test_reminder_never_moves_money_and_needs_the_human(stand: Stand) -> None:
    before = stand.bank.get("/v1/accounts", headers=stand.auth()).json()["items"][0]["balance"]["available"]
    reply = stand.chat("Напомни завтра заплатить Ковалёву 800 за аренду")
    # это напоминание, а не платёж: платёжного документа нет, деньги на месте
    assert reply["kind"] == "confirmation_required"
    doc = stand.bank.get(f"/v1/documents/{reply['pending_action']['document_id']}", headers=stand.auth()).json()
    assert doc["type"] == "assistant_reminder" and doc["status"] == "DRAFT"
    stand.press(doc["id"])
    after = stand.bank.get("/v1/accounts", headers=stand.auth()).json()["items"][0]["balance"]["available"]
    assert after == before
    payments = stand.bank.get("/v1/documents?limit=100", headers=stand.auth()).json()["items"]
    assert not [d for d in payments if d["type"] == "payment_order" and d["created_via"] == "agent"]

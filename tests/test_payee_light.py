"""«Светофор» проверки получателя в платеже (пункт 4.1): в каждом платеже помощник смотрит реестры и показывает цвет,
причину, источник и дату. Проверка ничего не блокирует и ничего не разрешает.

Живая связка внутри процесса: банк А по HTTP, помощник, реестры без сети (те же записи, что в `apps/registry`).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app as create_agent
from apps.agent.gateway.payee_registry import LocalPayeeRegistry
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
    registry: LocalPayeeRegistry

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.login['access_token']}"}

    def chat(self, text: str) -> dict[str, Any]:
        r = self.agent.post("/v1/chat", json={"message": text}, headers=self.auth)
        assert r.status_code == 200, r.text
        return r.json()

    def card_checks(self, document_id: str) -> list[dict[str, Any]]:
        r = self.agent.get(f"/v1/documents/{document_id}/checks", headers=self.auth)
        assert r.status_code == 200, r.text
        return r.json()["checks"]


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    os.environ["HW_TESTING"] = "1"
    clock = FixedClock(NOW)
    bank_app = create_bank(load_settings(HW_DATA_DIR=str(tmp_path / "bank")), clock, db_path=":memory:",
                           service_key="k", processing_delay_ms=0)  # fmt: skip
    registry = LocalPayeeRegistry(clock)
    settings = load_settings(
        HW_DATA_DIR=str(tmp_path / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://bank.test"
    )
    agent_app = create_agent(settings, clock, provider=StubProvider(), bank_transport=httpx.ASGITransport(app=bank_app),
                             read_backoff_s=(0,), payee_registry=registry)  # fmt: skip
    with TestClient(bank_app) as bank, TestClient(agent_app) as agent:
        login = bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        yield Stand(bank, agent, login, registry)


def light(checks: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((c for c in checks if c["code"] == "payee_registry"), None)


def test_new_payee_from_risk_registry_gets_a_yellow_light_in_the_card(stand: Stand) -> None:
    reply = stand.chat("Заплати ПромСнабКомплекту 300 за материалы по договору")
    assert reply["kind"] == "confirmation_required", reply["summary"]
    item = light(reply["checks"])
    assert item is not None and item["result"] == "warning" and item["source"] == "registry"
    assert item["registry"]["level"] == "yellow"
    reason = item["registry"]["reasons"][0]
    assert "повышенным риском" in reason["registry"] and reason["as_of"] == "16.11.2026"
    assert "Решение за вами" in item["text"]
    # карточка подписи получает ту же проверку — её показывает интерфейс банка
    doc_id = reply["pending_action"]["document_id"]
    assert light(stand.card_checks(doc_id)) == item
    # проверка ничего не блокирует и ничего не подписывает: документ ждёт человека
    doc = stand.bank.get(f"/v1/documents/{doc_id}", headers=stand.auth).json()
    assert doc["status"] == "DRAFT"


def test_regular_payee_and_usual_amount_are_checked_too(stand: Stand) -> None:
    """Реестры — в каждом платеже: иначе «признаков обмана не нашли» сказано о том, чего не смотрели (круг 2, Б-2)."""
    reply = stand.chat("Заплати Ковалёву 800 за аренду")
    assert reply["kind"] == "confirmation_required"
    item = light(reply["checks"])
    assert item is not None and item["result"] == "passed" and item["registry"]["level"] == "green"


def test_known_payee_excluded_from_the_register_is_a_warning_not_a_stop(stand: Stand) -> None:
    reply = stand.chat("Заплати Савицкому Олегу 163,70 за доставку")
    item = light(reply["checks"])
    assert item is not None and item["result"] == "failed" and "исключении" in reply["summary"]
    assert (reply.get("fraud") or {}).get("level", 0) < 2
    fraud = next(c for c in reply["checks"] if c["code"] == "fraud_risk")
    assert "не нашли" not in fraud["text"]


def test_unusually_large_amount_to_a_known_payee_is_checked_too(stand: Stand) -> None:
    reply = stand.chat("Заплати Ковалёву 2 500 за аренду")
    assert reply["kind"] == "confirmation_required"
    item = light(reply["checks"])
    assert item is not None and item["result"] == "passed" and item["registry"]["level"] == "green"


@pytest.mark.security
def test_silent_registry_neither_blocks_nor_reassures(stand: Stand) -> None:
    """Реестр не ответил: платёж готовится как обычно, а в карточке честно — «не смог проверить», без зелёного."""
    stand.registry.down = True
    reply = stand.chat("Заплати ПромСнабКомплекту 300 за материалы по договору")
    assert reply["kind"] == "confirmation_required"
    item = light(reply["checks"])
    assert item is not None and item["result"] == "not_checked" and item["registry"] is None
    assert "Не смог проверить" in item["text"]


def test_asking_to_check_the_payee_answers_with_reason_source_and_date(stand: Stand) -> None:
    reply = stand.chat("Этот ПромСнабКомплект вообще живой?")
    assert reply["kind"] == "answer" and reply["summary_source"] == "template"
    assert "есть запись в реестре" in reply["summary"] and "Платёж не заблокирован" in reply["summary"]
    assert "данные на 16.11.2026" in reply["summary"]
    assert light(reply["checks"])["registry"]["level"] == "yellow"

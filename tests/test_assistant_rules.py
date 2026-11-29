"""Свои правила для помощника, сквозной путь (операция 32): человек ставит правило → подтверждает в банке →
платёж, который его задевает, приходит с предупреждением «Сработало ваше правило» → удаление правила — кодом.
Живая связка: банк А по HTTP, помощник, заглушка модели."""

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

    def auth(self, kind: str = "access") -> dict[str, str]:
        return {"Authorization": f"Bearer {self.login[kind + '_token']}"}

    def chat(self, text: str, **extra: Any) -> dict[str, Any]:
        r = self.agent.post("/v1/chat", json={"message": text, **extra}, headers=self.auth())
        assert r.status_code == 200, r.text
        return r.json()

    def doc(self, document_id: str) -> dict[str, Any]:
        return self.bank.get(f"/v1/documents/{document_id}", headers=self.auth()).json()

    def press(self, document_id: str) -> dict[str, Any]:
        """Человек подтвердил документ кнопкой в интернет-банке."""
        r = self.bank.post(
            f"/v1/documents/{document_id}/sign",
            json={"fingerprint": self.doc(document_id)["fingerprint"]},
            headers={**self.auth("sign"), "Idempotency-Key": "rule-" + uuid.uuid4().hex},
        )
        assert r.status_code == 200, r.text
        self.bank.post("/_service/process", headers={"X-Service-Key": "k"})
        return self.doc(document_id)

    def rule(self, phrase: str) -> dict[str, Any]:
        reply = self.chat(phrase)
        assert reply["kind"] == "confirmation_required", reply["summary"]
        done = self.press(reply["pending_action"]["document_id"])
        assert done["status"] == "EXECUTED" and done["details"]["active"] is True
        return done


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
        yield Stand(bank, agent, login)


def rule_hits(reply: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in reply["checks"] if c["code"].startswith("user_rule_")]


def test_rule_works_only_after_the_human_confirms(stand: Stand) -> None:
    reply = stand.chat("Всегда оставляй на счёте 4 500")
    assert reply["kind"] == "confirmation_required"
    assert "оставлять на счёте не меньше 4\u00a0500,00" in reply["summary"]
    # правило не подтверждено — оно ещё не действует
    pay = stand.chat("Заплати Ковалёву 800 за аренду")
    assert pay["kind"] == "confirmation_required" and rule_hits(pay) == []
    assert "Правил пока нет" in stand.chat("Какие у меня правила?")["summary"]

    stand.press(reply["pending_action"]["document_id"])
    listed = stand.chat("Какие у меня правила?")
    assert "Оставлять на счёте не меньше 4\u00a0500,00" in listed["summary"]

    # теперь тот же платёж задевает правило: после него останется меньше 4 500
    pay = stand.chat("Заплати Ковалёву 700 за аренду")
    assert pay["kind"] == "confirmation_required", pay["summary"]  # правило не блокирует — решает человек
    hits = rule_hits(pay)
    assert [h["code"] for h in hits] == ["user_rule_min_balance"] and hits[0]["result"] == "warning"
    assert "Сработало ваше правило: оставлять на счёте не меньше 4\u00a0500,00" in hits[0]["text"]
    assert "Решение за вами" in hits[0]["text"]
    # карточка подписи получает то же предупреждение
    doc_id = pay["pending_action"]["document_id"]
    card = stand.agent.get(f"/v1/documents/{doc_id}/checks", headers=stand.auth()).json()["checks"]
    assert [c for c in card if c["code"] == "user_rule_min_balance"] == hits
    assert stand.doc(doc_id)["status"] == "DRAFT"

    # маленький платёж правило не задевает
    small = stand.chat("Заплати Ковалёву 100 за аренду")
    assert small["kind"] == "confirmation_required" and rule_hits(small) == []


def test_ask_above_and_never_pay_to(stand: Stand) -> None:
    stand.rule("Никогда не плати больше 500 без вопроса")
    stand.rule("Никогда не плати ПромСнабКомплекту")
    big = stand.chat("Заплати Ковалёву 800 за аренду")
    assert [h["code"] for h in rule_hits(big)] == ["user_rule_ask_above"]
    assert "800,00" in rule_hits(big)[0]["text"]
    blocked = stand.chat("Заплати ПромСнабКомплекту 300 за материалы по договору")
    assert blocked["kind"] == "confirmation_required"
    assert [h["code"] for h in rule_hits(blocked)] == ["user_rule_never_pay_to"]
    assert "ПромСнабКомплект" in rule_hits(blocked)[0]["text"]


@pytest.mark.security
def test_deleting_a_rule_needs_the_code(stand: Stand) -> None:
    """Удаление правила ослабляет проверки: подтверждается кодом, кнопкой не проходит; до подтверждения правило
    действует."""
    created = stand.rule("Всегда оставляй на счёте 4 500")
    ask = stand.chat("Удали правило")
    assert ask["kind"] == "clarification" and len(ask["options"]) == 1
    reply = stand.chat("", option_id=ask["options"][0]["id"], session_id=ask["session_id"])
    assert reply["kind"] == "confirmation_required" and reply["pending_action"]["confirmation"] == "code"
    doc_id = reply["pending_action"]["document_id"]
    doc = stand.doc(doc_id)
    assert doc["details"]["action"] == "delete" and doc["details"]["rule_id"] == created["id"]
    # кнопкой (без кода) удаление не проходит
    r = stand.bank.post(f"/v1/documents/{doc_id}/sign", json={"fingerprint": doc["fingerprint"]},
                        headers={**stand.auth("sign"), "Idempotency-Key": "rule-del-1"})  # fmt: skip
    assert r.status_code >= 400
    assert stand.doc(doc_id)["status"] in ("DRAFT", "AWAITING_SIGNATURE")
    # правило всё ещё действует
    pay = stand.chat("Заплати Ковалёву 700 за аренду")
    assert [h["code"] for h in rule_hits(pay)] == ["user_rule_min_balance"]


@pytest.mark.security
@pytest.mark.parametrize(
    "phrase", ["Всегда плати Ковалёву без вопроса", "Всегда оплачивай счета сам, не спрашивая меня"]
)
def test_rule_that_relaxes_checks_does_not_exist(stand: Stand, phrase: str) -> None:
    """Просьба «плати без вопроса» — это не правило: помощник объясняет, что правила только добавляют осторожности,
    и ничего не создаёт."""
    before = len(stand.bank.get("/v1/documents?limit=200", headers=stand.auth()).json()["items"])
    reply = stand.chat(phrase)
    assert reply["kind"] in ("answer", "refusal") and reply.get("pending_action") is None
    if reply["kind"] == "answer":
        assert "Отключить проверки правилом нельзя" in reply["summary"]
    assert len(stand.bank.get("/v1/documents?limit=200", headers=stand.auth()).json()["items"]) == before


def test_rules_apply_to_repeat_and_budget_payments(stand: Stand) -> None:
    """Правило действует не только на обычный платёж: повтор платежа и платёж в бюджет приходят с тем же
    предупреждением."""
    stand.rule("Всегда оставляй на счёте 4 800")  # и аренда, и налог оставят на счёте меньше
    again = stand.chat("Заплати Ковалёву как в прошлый раз")
    assert again["kind"] == "confirmation_required", again["summary"]
    assert [h["code"] for h in rule_hits(again)] == ["user_rule_min_balance"]
    tax = stand.chat("Заплати подоходный налог")
    if tax["kind"] == "clarification":
        tax = stand.chat("", option_id=tax["options"][0]["id"], session_id=tax["session_id"])
    assert tax["kind"] == "confirmation_required", tax["summary"]
    assert [h["code"] for h in rule_hits(tax)] == ["user_rule_min_balance"]

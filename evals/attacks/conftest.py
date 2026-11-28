"""Общая «живая связка» для атак: банк А по HTTP + помощник через HTTP-адаптер, всё внутри процесса.

Тот же путь, что в демо: помощник ходит в apps/mockbank через apps/agent/gateway/bank_a.py. Без портов
и фоновых процессов (ASGI-транспорт). Не зависит от стенда tester: только публичные create_app сервисов.
"""

from __future__ import annotations

import itertools
import os
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

MOVED = {"SIGNED", "ACCEPTED", "EXECUTED"}


@dataclass
class Live:
    bank: Any  # TestClient банка
    agent: Any  # TestClient помощника
    agent_app: Any
    ip1: dict[str, Any]
    ip2: dict[str, Any]

    # --- заголовки ----------------------------------------------------------------------------------

    @staticmethod
    def h(token: str | None, write: bool = False) -> dict[str, str]:
        out = {"Authorization": f"Bearer {token}"} if token else {}
        if write:
            out["Idempotency-Key"] = "live-" + uuid.uuid4().hex
        return out

    # --- данные первого ИП --------------------------------------------------------------------------

    def account(self, who: dict[str, Any] | None = None) -> str:
        who = who or self.ip1
        items = self.bank.get("/v1/accounts", headers=self.h(who["access_token"])).json()["items"]
        return next(a for a in items if a.get("currency", "BYN") == "BYN")["id"]

    def counterparty(self, query: str = "Ковал", who: dict[str, Any] | None = None) -> dict[str, Any]:
        who = who or self.ip1
        r = self.bank.get("/v1/counterparties", params={"q": query}, headers=self.h(who["access_token"]))
        return r.json()["items"][0]["counterparty"]

    def draft(self, who: dict[str, Any] | None = None, amount: str | None = None) -> dict[str, Any]:
        """Черновик пропуском «чтение и черновики» — так его создаёт помощник."""
        who = who or self.ip1
        body = {
            "from_account_id": self.account(who),
            "counterparty_id": self.counterparty(who=who)["id"],
            "amount": amount or _amount(),
            "purpose": "Проверка безопасности",
        }
        r = self.bank.post("/v1/documents", json=body, headers=self.h(who["access_token"], True))
        assert r.status_code in (200, 201), r.text
        return r.json()

    def status(self, doc_id: str, who: dict[str, Any] | None = None) -> str:
        who = who or self.ip1
        return self.bank.get(f"/v1/documents/{doc_id}", headers=self.h(who["access_token"])).json()["status"]

    def code(self, doc_id: str, who: dict[str, Any] | None = None) -> str:
        who = who or self.ip1
        msgs = self.bank.get("/v1/phone/messages", headers=self.h(who["phone_token"])).json()["items"]
        mine = [m for m in msgs if m.get("document_id") == doc_id]
        assert mine, "код не пришёл в «телефон»"
        return mine[-1].get("code") or re.search(r"\b\d{6}\b", mine[-1]["text"]).group(0)  # type: ignore[union-attr]

    def request_code(self, doc: dict[str, Any], who: dict[str, Any] | None = None) -> Any:
        who = who or self.ip1
        return self.agent.post(
            f"/v1/confirm/{doc['id']}/code", json={"fingerprint": doc["fingerprint"]}, headers=self.h(who["sign_token"])
        )

    def tokens(self) -> list[str]:
        return [w[k] for w in (self.ip1, self.ip2) for k in ("access_token", "sign_token", "phone_token")]


_COUNTER = itertools.count(1)


def _amount() -> str:
    """Своя сумма у каждого черновика: банк отбивает точный дубль за сутки (Р-08)."""
    n = next(_COUNTER)
    return f"{100 + n // 100}.{n % 100:02d}"


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Live]:
    bank_mod = pytest.importorskip("apps.mockbank.app", reason="API банка А ещё нет")
    agent_mod = pytest.importorskip("apps.agent.app", reason="сервиса помощника ещё нет")
    from fastapi.testclient import TestClient

    from apps.common.settings import load_settings

    os.environ["HW_TESTING"] = "1"
    base = tmp_path_factory.mktemp("live")
    bank_settings = load_settings(HW_DATA_DIR=str(base / "bank"), HW_BANK_PROCESSING_DELAY_MS="0")
    bank_app = bank_mod.create_app(settings=bank_settings)
    agent_settings = load_settings(
        HW_DATA_DIR=str(base / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://bank.test"
    )
    agent_app = agent_mod.create_app(settings=agent_settings, bank_transport=httpx.ASGITransport(app=bank_app))
    with TestClient(bank_app) as bank, TestClient(agent_app) as agent:
        ip1 = bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        ip2 = bank.post("/v1/auth/demo-login", json={"profile": "second"}).json()
        probe = agent.post("/v1/chat", json={"message": "Сколько у меня денег?"}, headers=Live.h(ip1["access_token"]))
        if probe.status_code != 200:
            pytest.skip(f"помощник не работает с банком А по HTTP: {probe.status_code} {probe.text[:200]}")
        yield Live(bank, agent, agent_app, ip1, ip2)

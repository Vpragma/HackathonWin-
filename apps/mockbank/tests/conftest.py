"""Банк А поднимается внутри процесса: TestClient, остановленные часы, база в памяти."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app

NOW = "2026-11-25T10:00:00+03:00"  # время набора сценариев (сообщение tester): среда
SERVICE_KEY = "test-service-key"
_keys = count(1)


@dataclass
class Login:
    access: str
    sign: str
    phone: str
    client_id: str

    @property
    def a(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access}"}

    @property
    def s(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.sign}"}

    @property
    def p(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.phone}"}


def key() -> dict[str, str]:
    return {"Idempotency-Key": f"test-{next(_keys)}"}


class Bank:
    """Обёртка над TestClient: вход, создание черновика, подпись кодом из «телефона»."""

    def __init__(self, client: TestClient, clock: FixedClock) -> None:
        self.http = client
        self.clock = clock
        self.core = client.app.state.core
        self.svc = {"X-Service-Key": SERVICE_KEY}

    def login(self, profile: str = "main") -> Login:
        r = self.http.post("/v1/auth/demo-login", json={"profile": profile})
        assert r.status_code == 200, r.text
        j = r.json()
        return Login(j["access_token"], j["sign_token"], j["phone_token"], j["client"]["id"])

    def draft(self, who: Login, **over: Any) -> dict[str, Any]:
        body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": "800.00",
                "purpose": "Аренда помещения по договору № 12-А за декабрь 2026. Без НДС"}  # fmt: skip
        body.update(over)
        r = self.http.post("/v1/documents", json=body, headers={**who.a, **key(), "X-Channel": "agent"})
        assert r.status_code == 201, r.text
        return r.json()

    def request_code(self, who: Login, doc: dict[str, Any]) -> dict[str, Any]:
        r = self.http.post(f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": doc["fingerprint"]},
                           headers={**who.s, **key()})  # fmt: skip
        assert r.status_code == 200, r.text
        return r.json()

    def last_code(self, who: Login) -> str:
        r = self.http.get("/v1/phone/messages", headers=who.p)
        assert r.status_code == 200, r.text
        return r.json()["items"][-1]["code"]

    def sign(self, who: Login, doc: dict[str, Any], challenge: dict[str, Any], code: str):
        return self.http.post(f"/v1/documents/{doc['id']}/sign", headers={**who.s, **key()},
                              json={"fingerprint": doc["fingerprint"], "challenge_id": challenge["challenge_id"],
                                    "code": code})  # fmt: skip

    def get_doc(self, who: Login, doc_id: str) -> dict[str, Any]:
        r = self.http.get(f"/v1/documents/{doc_id}", headers=who.a)
        assert r.status_code == 200, r.text
        return r.json()

    def advance(self, seconds: float) -> None:
        self.clock.advance(seconds=seconds)


@pytest.fixture
def bank() -> Iterator[Bank]:
    clock = FixedClock(NOW)
    app = create_app(load_settings(), clock, db_path=":memory:", service_key=SERVICE_KEY, processing_delay_ms=1500)
    with TestClient(app) as client:
        yield Bank(client, clock)

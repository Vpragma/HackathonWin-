"""Помощник и банк из ТЗ внутри теста: имитация API организаторов на их данных, без сети.

Модель по умолчанию — встроенные правила; можно подставить «облачную», чтобы проверить, что её не позовут.
"""

# ruff: noqa: E501  — длинные строки: проверки с текстами ответов

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from apps.agent.app import create_app as create_agent
from apps.agent.llm.base import LLMProvider
from apps.agent.llm.stub import StubProvider
from apps.agent.obs.journal import Journal
from apps.common.clock import FixedClock, SystemClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b
from apps.mockbank_tz.app import available
from apps.mockbank_tz.app import create_app as create_bank_tz

MAIN = 2000000020  # ИП Васин: главный клиент показа
SERVICE_KEY = "tz-test-service-key"
HAVE_DATA = available()
NO_DATA = "нет данных организаторов (work/tz/data)"


class TzSite:
    def __init__(self, tmp_path: Path, provider: LLMProvider | None = None, *,
                 now: str | None = "2026-12-01T10:00:00+03:00", isolated: bool | None = None,
                 **env: Any) -> None:  # fmt: skip
        self.clock = FixedClock(now) if now else SystemClock()  # без времени — настоящие часы (разговор в окне)
        settings = load_settings(HW_DATA_DIR=str(tmp_path), **env)
        self.bank_app = create_bank_tz(settings, self.clock, service_key=SERVICE_KEY, processing_delay_ms=0,
                                      isolated=isolated)  # fmt: skip
        self.bank = self.bank_app.state.bank
        self.bank_http = TestClient(self.bank_app)
        self.journal_dir = tmp_path / "journal"
        self.app = create_agent(
            settings,
            self.clock,
            provider=provider or StubProvider(),
            journal=Journal(self.journal_dir, clock=self.clock),
            bank_transport=httpx.ASGITransport(app=create_bank_a(settings, self.clock, db_path=tmp_path / "a.sqlite")),
            bank_b_transport=httpx.ASGITransport(app=create_bank_b(settings, self.clock, db_path=tmp_path / "b.sqlite")),
            bank_tz_transport=httpx.ASGITransport(app=self.bank_app),
            read_backoff_s=(0,),
        )
        self.http = TestClient(self.app)
        self.logins: dict[int, dict[str, Any]] = {}

    def login(self, client_id: int = MAIN) -> dict[str, Any]:
        if client_id not in self.logins:
            r = self.bank_http.post("/internal/v1/login", json={"clientId": client_id})
            assert r.status_code == 200, r.text
            self.logins[client_id] = r.json()
        return self.logins[client_id]

    def head(self, client_id: int = MAIN, which: str = "accessToken") -> dict[str, str]:
        return {"Authorization": f"Bearer {self.login(client_id)[which]}", "X-Bank": "tz"}

    def chat(self, message: str = "", *, client_id: int = MAIN, session_id: str | None = None,
             option_id: str | None = None) -> dict[str, Any]:  # fmt: skip
        body: dict[str, Any] = {"message": message}
        if session_id:
            body["session_id"] = session_id
        if option_id:
            body["option_id"] = option_id
        r = self.http.post("/v1/chat", json=body, headers=self.head(client_id))
        assert r.status_code == 200, r.text
        return r.json()

    def fault(self, endpoint: str, mode: str | None, **extra: Any) -> None:
        r = self.bank_http.put(f"/_service/faults/{endpoint}", json={"mode": mode, **extra},
                               headers={"X-Service-Key": SERVICE_KEY})  # fmt: skip
        assert r.status_code == 200, r.text

    def last_code(self, client_id: int = MAIN) -> str:
        head = {"Authorization": f"Bearer {self.login(client_id)['phoneToken']}", "X-Request-ID": str(uuid.uuid4())}
        box = self.bank_http.get("/internal/v1/phone/messages", headers=head).json()
        assert box, "код на телефон не приходил"
        return box[-1]["code"]

    def request_code(self, document_id: str, fingerprint: str, client_id: int = MAIN) -> httpx.Response:
        return self.http.post(f"/v1/confirm/{document_id}/code", json={"fingerprint": fingerprint},
                              headers=self.head(client_id, "signToken"))  # fmt: skip

    def sign(self, document_id: str, fingerprint: str, challenge_id: str, code: str,
             client_id: int = MAIN) -> httpx.Response:  # fmt: skip
        body = {"fingerprint": fingerprint, "challenge_id": challenge_id, "code": code}
        return self.http.post(f"/v1/confirm/{document_id}/sign", json=body, headers=self.head(client_id, "signToken"))

    def bank_requests(self) -> list[dict[str, Any]]:
        return list(self.bank.requests)

    def journal_text(self) -> str:
        path = self.journal_dir / "journal.jsonl"
        from apps.common import crypto  # журнал зашифрован при хранении: тесты читают его открытым текстом

        return crypto.read_text(path)

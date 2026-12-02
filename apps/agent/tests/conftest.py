"""Сервис помощника внутри теста: банк в памяти, заглушка модели, журнал во временном каталоге."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app
from apps.agent.gateway.demo_data import MAIN, SECOND, build_demo_bank
from apps.agent.gateway.memory import MemoryBank, phone_messages
from apps.agent.llm.base import LLMProvider
from apps.agent.llm.stub import StubProvider
from apps.agent.obs.journal import Journal
from apps.common.bank import LoginResult
from apps.common.clock import FixedClock
from apps.common.settings import load_settings


@dataclass
class Service:
    client: TestClient
    bank: MemoryBank
    main: LoginResult
    second: LoginResult
    journal_dir: Path
    clock: FixedClock
    app: Any

    @staticmethod
    def auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def chat(
        self,
        message: str = "",
        *,
        token: str | None = None,
        session_id: str | None = None,
        option_id: str | None = None,
    ) -> dict:
        body: dict[str, Any] = {"message": message}
        if session_id:
            body["session_id"] = session_id
        if option_id:
            body["option_id"] = option_id
        r = self.client.post("/v1/chat", json=body, headers=self.auth(token or self.main.access_token))
        assert r.status_code == 200, r.text
        return r.json()

    def stream(self, message: str, *, session_id: str | None = None) -> list[tuple[str, dict]]:
        body: dict[str, Any] = {"message": message}
        if session_id:
            body["session_id"] = session_id
        events: list[tuple[str, dict]] = []
        with self.client.stream("POST", "/v1/chat/stream", json=body, headers=self.auth(self.main.access_token)) as r:
            assert r.status_code == 200
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event:
                    events.append((event, json.loads(line[6:])))
                    event = None
        return events

    def journal_text(self) -> str:
        path = self.journal_dir / "journal.jsonl"
        from apps.common import crypto  # журнал зашифрован при хранении: тесты читают его открытым текстом

        return crypto.read_text(path)

    def llm_text(self) -> str:
        svc = self.app.state.agent
        return json.dumps([t.llm for t in svc.store.turns.values()], ensure_ascii=False)

    def documents(self, client_id: str = MAIN):
        return self.bank.clients[client_id].documents

    def last_code(self, document_id: str) -> str:
        msgs = [m for m in phone_messages(self.bank, self.main.phone_token) if m.document_id == document_id]
        assert msgs
        return msgs[-1].code or ""


def make_service(tmp_path: Path, provider: LLMProvider | None = None) -> Service:
    clock = FixedClock("2026-11-25T10:00:00+03:00")
    bank = build_demo_bank(clock)
    settings = load_settings(AGENT_BANK_ADAPTER="memory", HW_DATA_DIR=str(tmp_path))
    journal_dir = tmp_path / "journal"
    app = create_app(
        settings,
        clock,
        provider=provider or StubProvider(),
        journal=Journal(journal_dir, clock=clock),
        memory_bank=bank,
        read_backoff_s=(0,),
    )
    client = TestClient(app)
    return Service(
        client=client,
        bank=bank,
        main=bank.login(MAIN),
        second=bank.login(SECOND),
        journal_dir=journal_dir,
        clock=clock,
        app=app,
    )


@pytest.fixture
def svc(tmp_path: Path) -> Iterator[Service]:
    s = make_service(tmp_path)
    with s.client:
        yield s

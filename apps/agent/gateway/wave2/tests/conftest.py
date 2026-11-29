"""Окружения для контрактных тестов чтения второй волны: банк в памяти и банк А внутри теста (без сети)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx
import pytest

from apps.agent.gateway.demo_data import MAIN, SECOND, build_demo_bank
from apps.agent.gateway.wave2 import BankAGatewayWave2, MemoryGatewayWave2, extend_memory_bank
from apps.common.clock import FixedClock

NOW = "2026-11-25T10:00:00+03:00"
SERVICE_KEY = "wave2-contract-key"


@dataclass
class Env:
    name: str
    gw: Any  # основной ИП
    gw_other: Any  # второй ИП
    account_id: str  # расчётный счёт основного ИП
    other_account_id: str  # счёт второго ИП
    today: date
    create_request: Any = None  # async (gw) -> Document: черновик-заявка, чтобы проверить чтение по типу


def make_memory() -> Env:
    clock = FixedClock(NOW)
    bank = extend_memory_bank(build_demo_bank(clock))
    main, second = bank.login(MAIN), bank.login(SECOND)
    other_acc = next(iter(bank.clients[SECOND].accounts))
    return Env("memory", MemoryGatewayWave2(bank, main.access_token), MemoryGatewayWave2(bank, second.access_token),
               "acc_byn", other_acc, clock.today())  # fmt: skip


def make_bank_a() -> Env:
    from apps.mockbank.app import create_app

    return _make_http("bank_a", create_app, BankAGatewayWave2)


def make_bank_b() -> Env:
    from apps.agent.gateway.bank_b import BankBGateway
    from apps.mockbank_b.app import create_app

    return _make_http("bank_b", create_app, BankBGateway)


def _make_http(name: str, create_app: Any, gateway_cls: Any) -> Env:
    from fastapi.testclient import TestClient

    from apps.common.settings import load_settings

    clock = FixedClock(NOW)
    app = create_app(load_settings(), clock, db_path=":memory:", service_key=SERVICE_KEY, processing_delay_ms=0)
    service = TestClient(app)
    main = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    second = service.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    http = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.ASGITransport(app=app))
    return Env(name, gateway_cls(http, main["access_token"], trace_id="tr_w2"),
               gateway_cls(http, second["access_token"], trace_id="tr_w2"), "acc_main_byn", "acc_second_byn",
               clock.today())  # fmt: skip


@pytest.fixture(params=["memory", "bank_a", "bank_b"])
def env(request: pytest.FixtureRequest) -> Env:
    return {"memory": make_memory, "bank_a": make_bank_a, "bank_b": make_bank_b}[request.param]()

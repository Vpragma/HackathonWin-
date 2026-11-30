"""Договорный набор на переходниках, которые уже есть: банк А и банк Б. Так видно, что набор меряет то, что нужно, —
и что любой новый переходник проверяется теми же словами (docs/18-tz-day.md, «Подключить их API»)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.gateway.bank_b import BankBGateway
from apps.agent.gateway.money import BankAGatewayMoney
from apps.agent.gateway.tests.contract_kit import JUNK, AdapterCase, AdapterContract
from apps.common.clock import FixedClock
from apps.common.settings import load_settings

NOW = "2026-11-25T10:00:00+03:00"


@lru_cache(maxsize=4)
def bank(module: str) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Имитация банка внутри процесса — одна на набор: проверки берут свои черновики по своим ключам."""
    from importlib import import_module

    app = import_module(module).create_app(
        load_settings(), FixedClock(NOW), db_path=":memory:", service_key="k", processing_delay_ms=0
    )
    service = TestClient(app)
    main = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    second = service.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    return app, main, second


def http_case(name: str, module: str, make: Any) -> AdapterCase:
    app, main, second = bank(module)
    return AdapterCase(
        name,
        make=make,
        transport=lambda: httpx.ASGITransport(app=app),
        token=main["access_token"],
        other_token=second["access_token"],
        sign_token=main["sign_token"],
    )


# Что набор нашёл 30.11 в действующих переходниках (apps/agent/gateway/bank_a.py, файлы правит помощник Б): ответ «200»
# с пустым или чужим телом становится пустым списком (HttpBank._many), а предпроверка на «200» с HTML роняет
# JSONDecodeError вместо BankError (_request_read_post). Исправят — пометки снять: проверки станут обычными.
KNOWN = {"html-200", "пусто-200", "чужое-тело-200"}


class TestBankA(AdapterContract):
    known = KNOWN

    @pytest.fixture
    def case(self) -> AdapterCase:
        return http_case("bank_a", "apps.mockbank.app", BankAGatewayMoney)

    @pytest.mark.contract
    @pytest.mark.parametrize("junk", sorted(JUNK))
    async def test_junk_never_becomes_data(
        self, case: AdapterCase, junk: str, request: pytest.FixtureRequest
    ) -> None:
        if junk in self.known:
            request.applymarker(pytest.mark.xfail(reason="bank_a.py: мусор вместо ответа становится данными"))
        await AdapterContract.test_junk_never_becomes_data(self, case, junk)


class TestBankB(TestBankA):
    known = KNOWN - {"чужое-тело-200"}  # конверт банка Б чужое тело не пропускает

    @pytest.fixture
    def case(self) -> AdapterCase:
        return http_case("bank_b", "apps.mockbank_b.app", BankBGateway)

"""Окружения для контрактных тестов `BankGateway`: один набор тестов на все адаптеры.

Каждое окружение даёт: шлюз основного ИП, шлюз второго ИП, шлюз подписи основного ИП, чтение окна
«телефон», пульт сбоев, обработку подписанных документов и сдвиг часов. Новый адаптер (банк А по HTTP,
банк Б) добавляется сюда ещё одним параметром фикстуры.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import pytest

from apps.agent.gateway.demo_data import LABELS, MAIN, SECOND, build_demo_bank
from apps.agent.gateway.memory import MemoryGateway, phone_messages
from apps.agent.gateway.memory_signing import MemorySigningGateway
from apps.common.bank import BankGateway, SigningGateway
from apps.common.clock import FixedClock


class ContractEnv(Protocol):
    gw: BankGateway
    gw_other: BankGateway
    signer: SigningGateway
    access_token: str
    sign_token: str
    labels: dict[str, str]

    def last_code(self, document_id: str) -> str: ...

    def inject(self, method: str, code: str, mode: str = "once", phase: str = "before") -> None: ...

    def process(self) -> None: ...

    def advance(self, **delta: float) -> None: ...

    def signer_with(self, token: str) -> SigningGateway: ...

    def gateway_with(self, token: str) -> BankGateway: ...


@dataclass
class MemoryEnv:
    gw: Any
    gw_other: Any
    signer: Any
    access_token: str
    sign_token: str
    labels: dict[str, str]
    bank: Any
    clock: FixedClock
    phone_token: str

    def last_code(self, document_id: str) -> str:
        msgs = [m for m in phone_messages(self.bank, self.phone_token) if m.document_id == document_id]
        assert msgs, "в телефон не пришёл код"
        assert msgs[-1].code is not None
        return msgs[-1].code

    def inject(self, method: str, code: str, mode: str = "once", phase: str = "before") -> None:
        self.bank.inject(method, code, mode=mode, phase=phase)

    def process(self) -> None:
        self.bank.process_all()

    def advance(self, **delta: float) -> None:
        self.clock.advance(**delta)

    def signer_with(self, token: str) -> Any:
        return MemorySigningGateway(self.bank, token)

    def gateway_with(self, token: str) -> Any:
        return MemoryGateway(self.bank, token)


def make_memory_env() -> MemoryEnv:
    clock = FixedClock("2026-11-25T10:00:00+03:00")
    bank = build_demo_bank(clock)
    main = bank.login(MAIN)
    second = bank.login(SECOND)
    return MemoryEnv(
        gw=MemoryGateway(bank, main.access_token),
        gw_other=MemoryGateway(bank, second.access_token),
        signer=MemorySigningGateway(bank, main.sign_token),
        access_token=main.access_token,
        sign_token=main.sign_token,
        labels=LABELS,
        bank=bank,
        clock=clock,
        phone_token=main.phone_token,
    )


def make_bank_a_env() -> ContractEnv:
    """Банк А внутри теста: его create_app и httpx с ASGI-транспортом, без сети."""
    try:
        from apps.mockbank.app import create_app  # noqa: F401
    except ImportError:
        pytest.skip("банк А (apps/mockbank/app.py) ещё не готов")
    pytest.skip("окружение банка А для контрактных тестов подключается вместе с его API")


ADAPTERS = {"memory": make_memory_env, "bank_a": make_bank_a_env}


@pytest.fixture(params=sorted(ADAPTERS))
def env(request: pytest.FixtureRequest) -> ContractEnv:
    return ADAPTERS[request.param]()

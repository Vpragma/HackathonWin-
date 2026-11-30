"""Окружения для контрактных тестов `BankGateway`: один набор тестов на все адаптеры.

Каждое окружение даёт: шлюз основного ИП, шлюз второго ИП, шлюз подписи основного ИП, чтение окна
«телефон», пульт сбоев, обработку подписанных документов и сдвиг часов. Новый адаптер (банк А по HTTP,
банк Б) добавляется сюда ещё одним параметром фикстуры.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import pytest

from apps.agent.gateway.bank_a import BankAGateway
from apps.agent.gateway.bank_a_signing import BankASigningGateway
from apps.agent.gateway.bank_b import BankBGateway
from apps.agent.gateway.bank_b_signing import BankBSigningGateway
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
    similar: tuple[str, str, str]
    payee: tuple[str, str]  # как ищут получателя: название и оно же в дательном падеже
    purpose_code: str | None  # обязательное поле платежа, если банк его требует
    nsf_other: bool  # нехватку денег проверяем вторым клиентом: предел платежа основного меньше его остатка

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
    similar: tuple[str, str, str] = ("Белмебель", "cp_belmebel", "cp_belmebelservis")
    payee: tuple[str, str] = ("Ковалёв", "Ковалёву")
    purpose_code: str | None = None
    nsf_other: bool = False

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


BANK_A_KEY = "contract-service-key"
# ключи меток банка А → имена меток, которыми пользуются контрактные тесты
BANK_A_LABELS = {
    "@ip1": "@client_main",
    "@ip2": "@client_second",
    "@acc_byn": "@acc_byn",
    "@acc_usd": "@acc_usd",
    "@acc2_byn": "@acc_second_byn",
    "@kovalev": "@cp_kovalev",
    "@belmebel": "@cp_belmebeltorg",
    "@inv_418": "@inv_418",
    "@doc_draft1": "@doc_draft1",
    "@doc_draft2": "@doc_draft2",
    "@doc_rejected": "@doc_rejected",
    "@doc_executed": "@doc_executed",
}
# у банка Б свой клиент: те же роли меток — свои получатели, счета на оплату и документы
BANK_B_LABELS = {
    **BANK_A_LABELS,
    "@kovalev": "@cp_dobryhvost",
    "@belmebel": "@cp_lapafarm",
    "@inv_418": "@inv_farm",
}
FAULT_TYPES = {"BANK_UNAVAILABLE": "unavailable", "STATUS_UNKNOWN": "status_unknown"}


@dataclass
class BankAEnv:
    """Банк А внутри теста: его create_app, httpx с ASGI-транспортом для адаптера, TestClient для служебного."""

    gw: Any
    gw_other: Any
    signer: Any
    access_token: str
    sign_token: str
    labels: dict[str, str]
    similar: tuple[str, str, str]
    service: Any
    http: Any
    clock: FixedClock
    phone_token: str
    gateway_cls: Any = BankAGateway
    signer_cls: Any = BankASigningGateway
    payee: tuple[str, str] = ("Ковалёв", "Ковалёву")
    purpose_code: str | None = None
    nsf_other: bool = False
    other_tokens: dict[str, str] | None = None

    def last_code(self, document_id: str, *, other: bool = False) -> str:
        token = self.other_tokens["phone_token"] if other and self.other_tokens else self.phone_token
        r = self.service.get("/v1/phone/messages", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text
        msgs = [m for m in r.json()["items"] if m.get("document_id") == document_id]
        assert msgs, "в телефон не пришёл код"
        return msgs[-1]["code"]

    def inject(self, method: str, code: str, mode: str = "once", phase: str = "before") -> None:
        if phase == "after" or code not in FAULT_TYPES:
            pytest.skip(f"банк А: сбой {code} ({phase}) пультом не моделируется — проверено на адаптере тайм-аутами")
        r = self.service.post(
            "/_service/faults",
            json={"type": FAULT_TYPES[code], "mode": mode, "operation": method},
            headers={"X-Service-Key": BANK_A_KEY},
        )
        assert r.status_code == 201, r.text

    def process(self) -> None:
        r = self.service.post("/_service/process", headers={"X-Service-Key": BANK_A_KEY})
        assert r.status_code == 200, r.text

    def advance(self, **delta: float) -> None:
        self.clock.advance(**delta)

    def signer_with(self, token: str) -> Any:
        return self.signer_cls(self.http, token, trace_id="tr_contract")

    def gateway_with(self, token: str) -> Any:
        return self.gateway_cls(self.http, token, trace_id="tr_contract")


def make_bank_a_env() -> ContractEnv:
    """Банк А внутри теста: его create_app и httpx с ASGI-транспортом, без сети."""
    try:
        from apps.mockbank.app import create_app
    except ImportError:
        pytest.skip("банк А (apps/mockbank/app.py) ещё не готов")
    return _make_http_env(create_app, BankAGateway, BankASigningGateway, BANK_A_LABELS,
                          ("Стройдрев", "@cp_stroydrev", "@cp_stroydrevprom"))  # fmt: skip


def make_bank_b_env() -> ContractEnv:
    """Банк Б внутри теста: другой формат API, тот же набор тестов. Служебное (вход, «телефон», пульт) — у самого
    банка, как и у банка А; помощник ходит только в `/open-api/v2`."""
    from apps.mockbank_b.app import create_app

    return _make_http_env(create_app, BankBGateway, BankBSigningGateway, BANK_B_LABELS,
                          ("БинтСнаб", "@cp_bintsnab", "@cp_bintsnabtrade"), payee=("Добрый хвост", "Доброму хвосту"),
                          purpose_code="2101", nsf_other=True)  # fmt: skip


def _make_http_env(create_app: Any, gateway_cls: Any, signer_cls: Any, names: dict[str, str],
                   similar: tuple[str, str, str], **extra: Any) -> ContractEnv:  # fmt: skip
    from fastapi.testclient import TestClient

    from apps.common.settings import load_settings

    clock = FixedClock("2026-11-25T10:00:00+03:00")
    app = create_app(load_settings(), clock, db_path=":memory:", service_key=BANK_A_KEY, processing_delay_ms=0)
    service = TestClient(app)
    raw_labels = service.get("/_service/labels", headers={"X-Service-Key": BANK_A_KEY}).json()
    labels = {mine: raw_labels[theirs] for mine, theirs in names.items() if theirs in raw_labels}
    main = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    second = service.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    http = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.ASGITransport(app=app))
    return BankAEnv(
        gateway_cls=gateway_cls,
        signer_cls=signer_cls,
        gw=gateway_cls(http, main["access_token"], trace_id="tr_contract"),
        gw_other=gateway_cls(http, second["access_token"], trace_id="tr_contract"),
        signer=signer_cls(http, main["sign_token"], trace_id="tr_contract"),
        access_token=main["access_token"],
        sign_token=main["sign_token"],
        labels=labels,
        similar=(similar[0], raw_labels[similar[1]], raw_labels[similar[2]]),
        other_tokens=second,
        service=service,
        http=http,
        clock=clock,
        phone_token=main["phone_token"],
        **extra,
    )


ADAPTERS = {"memory": make_memory_env, "bank_a": make_bank_a_env, "bank_b": make_bank_b_env}


@pytest.fixture(params=sorted(ADAPTERS))
def env(request: pytest.FixtureRequest) -> ContractEnv:
    return ADAPTERS[request.param]()

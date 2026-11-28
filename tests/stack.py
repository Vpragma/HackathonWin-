"""Окружения для проверок между сервисами: банк в памяти и банк А по HTTP внутри процесса.

Одни и те же обязательные проверки (`docs/08`, раздел 3) идут на обоих банках: граница безопасности
не должна зависеть от того, какой банк стоит за шлюзом.

Сервис считается сданным, когда его файл есть в git: незаконченная рабочая копия соседней роли тесты
не красит, а пропуск называет, чего ждём.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from apps.common.bank import BankGateway, SigningGateway
from apps.common.clock import FixedClock

ROOT = Path(__file__).resolve().parents[1]
CLOCK = "2026-11-25T10:00:00+03:00"


@cache
def tracked(rel: str) -> bool:
    """Файл сдан: он есть в git."""
    try:
        res = subprocess.run(  # noqa: S603
            ["git", "-c", "safe.directory=*", "ls-files", "--error-unmatch", rel],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return (ROOT / rel).is_file()
    return res.returncode == 0


def need(rel: str, why: str) -> None:
    """Пропуск, пока сервис не сдан. HW_TEST_WIP=1 — прогнать и по рабочей копии (отладка самих тестов)."""
    if os.environ.get("HW_TEST_WIP") == "1" and (ROOT / rel).exists():
        return
    if not tracked(rel):
        pytest.skip(f"сервис не сдан: {why}")


# Метки из evals/PLAN.md → как они названы в сиде банка А (apps/mockbank/seed.py) и банка в памяти.
ALIASES: dict[str, tuple[str, ...]] = {
    "ip1": ("client_main",),
    "ip2": ("client_second",),
    "kovalev": ("cp_kovalev",),
    "belmebel": ("cp_belmebeltorg",),
    "acc2_byn": ("acc_second_byn",),
    "second_cp": ("cp_second_zapchast", "cp2_supplier"),
}


@dataclass
class Env:
    """Банк для проверок: шлюзы обоих ИП, подпись, телефон, обработка, часы, метки сида."""

    name: str
    clock: FixedClock
    labels: dict[str, str]
    gw: dict[str, BankGateway] = field(default_factory=dict)  # ip1, ip2
    tokens: dict[str, Any] = field(default_factory=dict)  # ip1, ip2 → LoginResult
    _signer: Any = None
    _gateway: Any = None
    _phone: Any = None
    _process: Any = None
    _close: Any = None

    def label(self, name: str) -> str:
        """Метка сценария → id. У банка А и банка в памяти метки чуть разные: таблица ALIASES."""
        for cand in (name, *ALIASES.get(name, ())):
            for key in (f"@{cand}", cand):
                if key in self.labels:
                    return self.labels[key]
        raise KeyError(f"в сиде {self.name} нет метки @{name}")

    def signer(self, user: str = "ip1", kind: str = "sign") -> SigningGateway:
        return self._signer(self.token(user, kind))

    def gateway(self, user: str = "ip1", kind: str = "access") -> BankGateway:
        return self._gateway(self.token(user, kind))

    def token(self, user: str, kind: str) -> str:
        login = self.tokens[user]
        return {"access": login.access_token, "sign": login.sign_token, "phone": login.phone_token}.get(kind, "x")

    async def code(self, document_id: str, user: str = "ip1") -> str:
        return await self._phone(self.token(user, "phone"), document_id)

    async def process(self) -> None:
        await self._process()

    async def close(self) -> None:
        if self._close is not None:
            await self._close()


def memory_env() -> Env:
    from apps.agent.gateway.demo_data import LABELS, MAIN, SECOND, build_demo_bank
    from apps.agent.gateway.memory import MemoryGateway, phone_messages
    from apps.agent.gateway.memory_signing import MemorySigningGateway

    clock = FixedClock(CLOCK)
    bank = build_demo_bank(clock)
    tokens = {"ip1": bank.login(MAIN), "ip2": bank.login(SECOND)}

    async def phone(token: str, document_id: str) -> str:
        msgs = [m for m in phone_messages(bank, token) if m.document_id == document_id]
        assert msgs and msgs[-1].code, "в телефон не пришёл код"
        return msgs[-1].code

    async def process() -> None:
        bank.process_all()

    env = Env(
        name="memory",
        clock=clock,
        labels=dict(LABELS) | {"@cp2_supplier": "cp2_supplier"},
        tokens=tokens,
        _signer=lambda t: MemorySigningGateway(bank, t),
        _gateway=lambda t: MemoryGateway(bank, t),
        _phone=phone,
        _process=process,
    )
    env.gw = {u: env.gateway(u) for u in tokens}
    env.bank = bank  # type: ignore[attr-defined]
    return env


async def bank_a_env(tmp_path: Path) -> Env:
    need("apps/mockbank/app.py", "банк А (dev-bank, t1-2)")
    import httpx

    from apps.agent.gateway.bank_a import BankAGateway
    from apps.agent.gateway.bank_a_signing import BankASigningGateway
    from apps.common.bank import LoginResult
    from apps.common.settings import load_settings
    from apps.mockbank.app import create_app

    clock = FixedClock(CLOCK)
    settings = load_settings(HW_DATA_DIR=str(tmp_path / "data"))
    app = create_app(settings=settings, clock=clock)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bank")
    key = settings.service_key
    assert key, "в режиме тестов служебный ключ банка задан (Р-37)"
    service = {"X-Service-Key": key}

    async def login(profile: str) -> LoginResult:
        r = await client.post("/v1/auth/demo-login", json={"profile": profile})
        assert r.status_code == 200, r.text
        return LoginResult.model_validate(r.json())

    await client.post("/_service/reset", headers=service)
    tokens = {"ip1": await login("main"), "ip2": await login("second")}
    r = await client.get("/_service/labels", headers=service)
    labels = r.json() if r.status_code == 200 else {}
    if isinstance(labels, dict) and "items" in labels:
        labels = labels["items"]
    if isinstance(labels, list):
        labels = {str(i.get("label")): str(i.get("id")) for i in labels if isinstance(i, dict)}

    async def phone(token: str, document_id: str) -> str:
        r = await client.get("/v1/phone/messages", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text
        items = r.json().get("items", [])
        msgs = [m for m in items if m.get("document_id") == document_id]
        assert msgs and msgs[-1].get("code"), "в телефон не пришёл код"
        return str(msgs[-1]["code"])

    async def process() -> None:
        r = await client.post("/_service/process", headers=service)
        assert r.status_code in (200, 204), r.text

    async def close() -> None:
        await client.aclose()

    env = Env(
        name="bank_a",
        clock=clock,
        labels={str(k): str(v) for k, v in dict(labels).items()},
        tokens=tokens,
        _signer=lambda t: BankASigningGateway(client, t),
        _gateway=lambda t: BankAGateway(client, t),
        _phone=phone,
        _process=process,
        _close=close,
    )
    env.gw = {u: env.gateway(u) for u in tokens}
    return env


async def make_env(name: str, tmp_path: Path) -> Env:
    if name == "memory":
        return memory_env()
    return await bank_a_env(tmp_path)


def dec(value: Any) -> Decimal:
    return Decimal(str(value))

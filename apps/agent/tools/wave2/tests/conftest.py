"""Обвязка тестов операций второй волны: контекст операции поверх банка А (внутри теста) или банка в памяти.

Шлюз с журналом здесь — тестовый наследник `JournaledGateway`, который пропускает и чтение второй волны:
в рабочем сервисе это делает dev-agent в самом `JournaledGateway` (точка подключения, Р-45).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from apps.agent.gateway.demo_data import MAIN, build_demo_bank
from apps.agent.gateway.journaled import JournaledGateway
from apps.agent.gateway.wave2 import BankAGatewayWave2, MemoryGatewayWave2, extend_memory_bank
from apps.agent.obs.journal import Journal, TraceLog
from apps.agent.privacy.labeler import Labeler
from apps.agent.tools.context import FactBook, OpContext, OpResult, SessionView
from apps.agent.tools.registry import Registry
from apps.agent.tools.wave2 import register_all
from apps.common.bank import DRAFT_METHODS, READ_METHODS
from apps.common.bank_wave2 import WAVE2_READ_METHODS
from apps.common.clock import FixedClock
from apps.common.settings import load_settings

NOW = "2026-11-25T10:00:00+03:00"
SERVICE_KEY = "tools-wave2-key"
ALLOWED = READ_METHODS | DRAFT_METHODS | WAVE2_READ_METHODS


class Wave2Journaled(JournaledGateway):
    """Как `JournaledGateway`, плюс чтение второй волны. Методов подписи по-прежнему нет."""

    async def tracked(self, name: str, *args: Any, **kwargs: Any) -> tuple[Any, str | None]:
        if name not in ALLOWED:
            raise AttributeError(name)
        holder: dict[str, str | None] = {}
        result = await self._call(name, getattr(self._inner, name), args, kwargs, holder)
        return result, holder.get("event_id")

    def __getattr__(self, name: str) -> Any:
        if name not in ALLOWED:
            raise AttributeError(name)
        method = getattr(self._inner, name)

        async def call(*args: Any, **kwargs: Any) -> Any:
            return await self._call(name, method, args, kwargs)

        return call

    def for_step(self, step: str | None, parent_id: str | None) -> Wave2Journaled:
        return Wave2Journaled(self._inner, self._log, read_attempts=self.read_attempts, backoff_s=self.backoff_s,
                              step=step, parent_id=parent_id, calls=self.calls)  # fmt: skip


@dataclass
class Harness:
    name: str
    inner: Any
    gw: Wave2Journaled
    log: TraceLog
    journal: Journal
    labeler: Labeler
    clock: FixedClock
    registry: Registry
    labels: dict[str, str]
    service: Any = None  # TestClient банка А для служебных вызовов
    session: SessionView = field(default_factory=SessionView)
    facts: FactBook = field(default_factory=FactBook)
    turn: int = 1
    step_no: int = 0

    def ctx(self) -> OpContext:
        self.step_no += 1
        step = f"s{self.step_no}"
        return OpContext(gw=self.gw.for_step(step, None), log=self.log, labeler=self.labeler, clock=self.clock,
                         settings=load_settings(HW_DATA_DIR=str(self.data_dir)), facts=self.facts,
                         session=self.session, step_id=step, session_id="ses_w2", turn=self.turn,
                         trace_id=self.log.trace_id, payee_registry=self.payee_registry)  # fmt: skip

    data_dir: Any = None

    @property
    def payee_registry(self) -> Any:
        """Реестры без сети — те же записи, что в сервисе `apps/registry`; один объект на весь тест."""
        if self._payee_registry is None:
            from apps.agent.gateway.payee_registry import LocalPayeeRegistry

            self._payee_registry = LocalPayeeRegistry(self.clock)
        return self._payee_registry

    _payee_registry: Any = None

    async def run(self, op_name: str, /, **args: Any) -> OpResult:
        op = self.registry.get(op_name)
        assert op is not None, op_name
        return await op.handler(self.ctx(), op.input_model.model_validate(args))

    def fact(self, result: OpResult, label_part: str) -> Any:
        for fid in result.fact_ids:
            f = self.facts.by_id(fid)
            if f is not None and label_part in f.label:
                return f
        raise AssertionError(f"нет факта «{label_part}»: {[self.facts.by_id(i).label for i in result.fact_ids]}")

    def process(self) -> None:
        assert self.service is not None
        self.service.post("/_service/process", headers={"X-Service-Key": SERVICE_KEY})

    def label(self, name: str) -> str:
        return self.labels[name]


def _journal(clock: FixedClock) -> tuple[Journal, TraceLog, Labeler]:
    journal = Journal(clock=clock)
    labeler = Labeler()
    log = TraceLog(journal, trace_id="tr_w2", session_id="ses_w2", user="user_w2", turn=1, labeler=labeler)
    return journal, log, labeler


def make_bank_a(tmp_path: Any) -> Harness:
    from fastapi.testclient import TestClient

    from apps.mockbank.app import create_app

    clock = FixedClock(NOW)
    app = create_app(load_settings(), clock, db_path=":memory:", service_key=SERVICE_KEY, processing_delay_ms=0)
    service = TestClient(app)
    labels = service.get("/_service/labels", headers={"X-Service-Key": SERVICE_KEY}).json()
    login = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    http = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.ASGITransport(app=app))
    inner = BankAGatewayWave2(http, login["access_token"], trace_id="tr_w2")
    journal, log, labeler = _journal(clock)
    reg = Registry()
    register_all(reg)
    h = Harness("bank_a", inner, Wave2Journaled(inner, log, backoff_s=(0,)), log, journal, labeler, clock, reg,
                labels, service=service)  # fmt: skip
    h.data_dir = tmp_path
    h.login = login  # type: ignore[attr-defined]
    return h


def make_memory(tmp_path: Any) -> Harness:
    clock = FixedClock(NOW)
    bank = extend_memory_bank(build_demo_bank(clock))
    login = bank.login(MAIN)
    inner = MemoryGatewayWave2(bank, login.access_token)
    journal, log, labeler = _journal(clock)
    reg = Registry()
    register_all(reg)
    h = Harness("memory", inner, Wave2Journaled(inner, log, backoff_s=(0,)), log, journal, labeler, clock, reg, {})
    h.data_dir = tmp_path
    return h


@pytest.fixture
def h(tmp_path: Any) -> Harness:
    """Банк А внутри теста — основной стенд операций второй волны (данные, как на демо)."""
    return make_bank_a(tmp_path)


@pytest.fixture(params=["bank_a", "memory"])
def hh(request: pytest.FixtureRequest, tmp_path: Any) -> Harness:
    """Оба банка: для операций чтения, которые обязаны работать на любом адаптере."""
    return make_bank_a(tmp_path) if request.param == "bank_a" else make_memory(tmp_path)

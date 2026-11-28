from __future__ import annotations

from dataclasses import dataclass

import pytest

from apps.agent.gateway.demo_data import LABELS, MAIN, build_demo_bank
from apps.agent.gateway.journaled import JournaledGateway
from apps.agent.gateway.memory import MemoryBank, MemoryGateway
from apps.agent.obs.journal import Journal, TraceLog
from apps.agent.privacy.labeler import Labeler
from apps.agent.tools.context import FactBook, OpContext, SessionView
from apps.agent.tools.registry import Registry, build_registry
from apps.common.clock import FixedClock
from apps.common.settings import load_settings


@dataclass
class Harness:
    bank: MemoryBank
    journal: Journal
    log: TraceLog
    gw: JournaledGateway
    labeler: Labeler
    session: SessionView
    facts: FactBook
    registry: Registry
    clock: FixedClock
    labels: dict[str, str]
    step_no: int = 0

    def ctx(self) -> OpContext:
        self.step_no += 1
        step = f"s{self.step_no}"
        return OpContext(
            gw=self.gw.for_step(step, None),
            log=self.log,
            labeler=self.labeler,
            clock=self.clock,
            settings=load_settings(),
            facts=self.facts,
            session=self.session,
            step_id=step,
            session_id="ses_test",
            turn=1,
            trace_id=self.log.trace_id,
        )

    async def run(self, name: str, **args):
        op = self.registry.get(name)
        assert op is not None
        return await op.handler(self.ctx(), op.input_model.model_validate(args))


@pytest.fixture
def h() -> Harness:
    clock = FixedClock("2026-11-25T10:00:00+03:00")
    bank = build_demo_bank(clock)
    login = bank.login(MAIN)
    journal = Journal(clock=clock)
    labeler = Labeler()
    log = TraceLog(journal, trace_id="tr_test", session_id="ses_test", user="user_test", turn=1, labeler=labeler)
    gw = JournaledGateway(MemoryGateway(bank, login.access_token), log, backoff_s=(0,))
    return Harness(
        bank=bank,
        journal=journal,
        log=log,
        gw=gw,
        labeler=labeler,
        session=SessionView(),
        facts=FactBook(),
        registry=build_registry(),
        clock=clock,
        labels=LABELS,
    )

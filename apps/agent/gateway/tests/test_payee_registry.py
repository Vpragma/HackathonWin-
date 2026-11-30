"""Клиент реестров: по сети и без сети отвечают одинаково; не ответил — «не удалось проверить», а не «чисто»."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from apps.agent.gateway.payee_registry import HttpPayeeRegistry, LocalPayeeRegistry, RegistryUnavailable, to_check
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.seed import generate
from apps.registry.app import create_app

NOW = "2026-11-25T10:00:00+03:00"
TODAY = date(2026, 11, 25)


def unp_of(cp_id: str) -> str:
    return next(cp.unp for cp in generate(TODAY).counterparties if cp.id == cp_id)


def http() -> tuple[HttpPayeeRegistry, object]:
    app = create_app(load_settings(), FixedClock(NOW))
    return HttpPayeeRegistry("http://registry.test", transport=httpx.ASGITransport(app=app)), app


@pytest.mark.parametrize("cp_id", ["cp_promsnab", "cp_savitsky_o", "cp_kovalev", "cp_steklodekor"])
async def test_network_and_local_registries_agree(cp_id: str) -> None:
    remote, _ = http()
    local = LocalPayeeRegistry(FixedClock(NOW))
    a, b = await remote.check(unp_of(cp_id)), await local.check(unp_of(cp_id))
    assert a.level == b.level and a.reasons == b.reasons


async def test_reasons_are_words_with_source_and_date() -> None:
    remote, _ = http()
    found = await remote.check(unp_of("cp_promsnab"))
    assert found.level == "yellow" and len(found.reasons) == 1  # «действует» рядом с записью о риске не показываем
    reason = found.reasons[0]
    assert "повышенным риском" in reason.registry and "повышенным риском" in reason.finding
    assert reason.as_of == "16.11.2026"
    green = await remote.check(unp_of("cp_kovalev"))
    assert green.level == "green" and green.reasons[0].finding == "получатель действует"


async def test_silent_registry_is_not_a_clean_result() -> None:
    remote, app = http()
    app.state.down = True
    with pytest.raises(RegistryUnavailable):
        await remote.check(unp_of("cp_kovalev"))
    local = LocalPayeeRegistry(FixedClock(NOW))
    local.down = True
    with pytest.raises(RegistryUnavailable):
        await local.check(unp_of("cp_kovalev"))

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"records": "нет"})

    with pytest.raises(RegistryUnavailable):
        await HttpPayeeRegistry("http://registry.test", transport=httpx.MockTransport(broken)).check("991000016")

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет связи", request=request)

    with pytest.raises(RegistryUnavailable):
        await HttpPayeeRegistry("http://registry.test", transport=httpx.MockTransport(refused)).check("991000016")


async def test_silent_registry_does_not_slow_every_payment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Реестры спрашивают в каждом платеже: молчащий сервис ждём один раз, потом четверть минуты не спрашиваем."""
    from apps.agent.gateway import payee_registry

    now, calls = [100.0], []
    monkeypatch.setattr(payee_registry.time, "monotonic", lambda: now[0])

    def refused(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        raise httpx.ConnectError("нет связи", request=request)

    registry = HttpPayeeRegistry("http://registry.test", transport=httpx.MockTransport(refused))
    for _ in range(3):
        with pytest.raises(RegistryUnavailable):
            await registry.check("991000016")
    assert len(calls) == 1
    now[0] += payee_registry.DOWN_PAUSE_S + 1
    with pytest.raises(RegistryUnavailable):
        await registry.check("991000016")
    assert len(calls) == 2


def test_level_rules() -> None:
    now = FixedClock(NOW).now()

    def level(*findings: str) -> str:
        rows = [{"registry": "egr", "finding": f, "as_of": "2026-11-20"} for f in findings]
        return to_check(rows, now).level

    assert level() == "green" and level("active") == "green"
    assert level("active", "enforcement") == "yellow" and level("high_risk") == "yellow"
    assert level("high_risk", "bankruptcy") == "red" and level("excluded") == "red" and level("liquidation") == "red"

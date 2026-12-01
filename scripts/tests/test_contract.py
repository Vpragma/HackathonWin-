"""Таблица портов и префиксов в скриптах совпадает с замороженным контрактом (apps/common/settings.py, Р-02, Р-03).

Скрипты держат свою копию таблицы, потому что работают и на системном Python без зависимостей.
Этот тест не даст копиям разойтись.
"""

from __future__ import annotations

from apps.common import settings as contract
from scripts import check, serve
from scripts.tests.test_dev import hwcommon


def test_service_offsets_match_contract():
    offsets = {svc.name: svc.offset for svc in hwcommon.SERVICES}
    assert offsets == {
        "mockbank": contract.PORT_BANK_A,
        "agent": contract.PORT_AGENT,
        "mockbank-b": contract.PORT_BANK_B,
        "registry": contract.PORT_REGISTRY,
        "mockbank-tz": contract.PORT_BANK_TZ,
    }
    assert hwcommon.WEB_OFFSET == contract.PORT_WEB


def test_human_ports_match_contract():
    assert hwcommon.HUMAN_PORT_BASE == contract.Settings.model_fields["port_base"].default
    assert hwcommon.HUMAN_WEB_PORT == 5173
    assert serve.HUMAN_PORT_BASE == hwcommon.HUMAN_PORT_BASE


def test_proxy_prefixes_match_contract():
    prefixes = set(serve.upstreams({"HW_PORT_BASE": "8100"}))
    assert prefixes == {
        contract.WEB_PREFIX_BANK,
        contract.WEB_PREFIX_AGENT,
        contract.WEB_PREFIX_BANK_B,
        contract.WEB_PREFIX_BANK_TZ,
        contract.WEB_PREFIX_REGISTRY,
    }


def test_proxy_targets_follow_offsets():
    table = serve.upstreams({"HW_PORT_BASE": "8100"})
    assert table[contract.WEB_PREFIX_BANK][0].endswith(f":{8100 + contract.PORT_BANK_A}")
    assert table[contract.WEB_PREFIX_AGENT][0].endswith(f":{8100 + contract.PORT_AGENT}")
    assert table[contract.WEB_PREFIX_BANK_B][0].endswith(f":{8100 + contract.PORT_BANK_B}")
    assert table[contract.WEB_PREFIX_REGISTRY][0].endswith(f":{8100 + contract.PORT_REGISTRY}")


def test_common_zone_and_lead_alias():
    zone = check.merge_zones(["lead"])
    assert zone.name == "common"
    assert "apps/common" in zone.py and "conftest.py" in zone.py
    assert zone.security
    assert check.zones()["all"].security


def test_zone_split_by_decisions_45_46(monkeypatch):
    """Р-45, Р-46: подкаталоги второй волны — dev-bank, объяснение и каналы — devops; у dev-agent их нет."""
    calls = []

    def fake_run(args, **kwargs):
        calls.append(list(args))
        return check.hw.RunResult(0, "1 passed in 0.1s")

    monkeypatch.setattr(check.hw, "run_capture", fake_run)
    agent = check.merge_zones(["dev-agent"])
    assert set(agent.exclude) == {"apps/agent/tools/wave2", "apps/agent/gateway/wave2", "apps/agent/explain/views"}
    checker = check.Checker(agent, strict=False, e2e=False, verbose=False)
    monkeypatch.setattr(checker, "has_module", lambda name: True)
    checker.step_pytest()
    checker.step_security()
    checker.step_ruff()
    for args in calls:
        joined = " ".join(args)
        if "pytest" in joined:
            assert "--ignore=apps/agent/explain/views" in joined and "--ignore=apps/agent/tools/wave2" in joined
        if "ruff" in joined:
            assert "apps/agent/gateway/wave2" in joined
    assert "apps/agent/tools/wave2" in check.merge_zones(["dev-bank"]).py
    assert {"apps/agent/explain/views", "apps/mcp", "apps/telegram"} <= set(check.merge_zones(["devops"]).py)
    both = check.merge_zones(["dev-agent", "devops"])
    assert "apps/agent/explain/views" not in both.exclude  # своё у второй зоны не исключается
    assert check.zones()["all"].exclude == []  # полная проверка гоняет всё


def test_security_step_stays_inside_zone(monkeypatch):
    """Просьба lead: граница безопасности по зоне гоняет только каталоги зоны, весь проект — только полная."""
    calls = []

    def fake_run(args, **kwargs):
        calls.append([a for a in args if not a.startswith("-") and "python" not in a.lower()])
        return check.hw.RunResult(0, "1 passed in 0.1s")

    monkeypatch.setattr(check.hw, "run_capture", fake_run)
    checker = check.Checker(check.merge_zones(["devops"]), strict=False, e2e=False, verbose=False)
    monkeypatch.setattr(checker, "has_module", lambda name: True)
    monkeypatch.setattr(checker, "has_venv", True)  # в рабочей копии помощника своего .venv нет, проверяем не его
    checker.step_security()
    paths = calls[-1]
    assert "scripts" in paths
    mine = {"apps/agent/explain/views", "apps/mcp", "apps/telegram"}  # Р-46
    others = [p for p in paths if p.startswith(("apps", "evals", "tests")) and p not in mine]
    assert others == []  # своя зона: скрипты, объяснение и каналы (Р-46), чужих каталогов нет

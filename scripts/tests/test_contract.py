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

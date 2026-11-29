"""Операция 35 «Проверка получателя» и «светофор» в платеже: цвет, причина, источник и дата; ничего не блокирует."""

from __future__ import annotations

import pytest

from apps.agent.tools.wave2.stub_rules import match
from apps.agent.tools.wave2.tests.conftest import Harness

pytestmark = pytest.mark.e2e


def registry_item(result):  # noqa: ANN001, ANN201
    return next((c for c in result.checks if c.code == "payee_registry"), None)


async def test_named_payee_with_a_record(h: Harness) -> None:
    if h.name != "bank_a":
        pytest.skip("записи реестров привязаны к УНП исходных данных банка А")
    r = await h.run("check_payee", counterparty_id="cp_promsnab")
    assert r.status == "ok" and r.keep_template
    item = registry_item(r)
    assert item.result == "warning" and item.source == "registry" and item.registry.level == "yellow"
    assert "повышенным риском" in item.text and "Решение за вами" in item.text
    assert r.summary_lines[0].startswith("ООО «ПромСнабКомплект»: есть запись в реестре")
    assert any("Платёж не заблокирован" in line for line in r.summary_lines)
    assert any("данные на 16.11.2026" in line for line in r.summary_lines)


async def test_excluded_entrepreneur_is_red_and_clean_payee_is_green(h: Harness) -> None:
    if h.name != "bank_a":
        pytest.skip("записи реестров привязаны к УНП исходных данных банка А")
    red = registry_item(await h.run("check_payee", counterparty_id="cp_savitsky_o"))
    assert red.result == "failed" and red.registry.level == "red" and "исключении" in red.text
    green = await h.run("check_payee", counterparty_id="cp_kovalev")
    item = registry_item(green)
    assert item.result == "passed" and item.registry.level == "green"
    assert green.summary_lines[0].endswith("замечаний нет.")


async def test_unnamed_payee_offers_those_who_wait_for_signature(h: Harness) -> None:
    r = await h.run("check_payee")
    assert r.status == "clarification" and r.clarification.operation == "check_payee"
    assert "Кого проверить" in r.clarification.question
    for option in r.clarification.options:
        assert option.payload["counterparty_id"].startswith("cp")


async def test_silent_registry_says_not_checked(h: Harness) -> None:
    h.payee_registry.down = True
    r = await h.run("check_payee", counterparty_id="cp_kovalev")
    item = registry_item(r)
    assert r.status == "ok" and item.result == "not_checked" and item.registry is None
    assert "не удалось проверить" in r.summary_lines[0] and "Платёж не заблокирован" in r.summary_lines[1]


async def test_unknown_payee_is_not_found(h: Harness) -> None:
    r = await h.run("check_payee", counterparty_id="Несуществующий Завод")
    assert r.status == "error" and r.error.code == "NOT_FOUND"


def test_phrases_reach_the_operation() -> None:
    assert match("Проверь этого поставщика") == ("check_payee", {})
    assert match("Правер гэтага пастаўшчыка") == ("check_payee", {})
    assert match("Этот [КОНТРАГЕНТ_2] вообще живой?") == ("check_payee", {"counterparty_id": "[КОНТРАГЕНТ_2]"})
    assert match("Проверь получателя [КОНТРАГЕНТ_1] по реестрам") == (
        "check_payee",
        {"counterparty_id": "[КОНТРАГЕНТ_1]"},
    )

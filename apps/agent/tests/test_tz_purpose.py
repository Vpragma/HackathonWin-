"""Назначение — только суть, «поменяй месяц на декабрь» меняет только месяц (запись 02.12 11:45, п. 2; С4)."""

from __future__ import annotations

import pytest

from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite
from apps.agent.tools.tz.pay import purpose_core, swap_month


@pytest.mark.parametrize(
    ("raw", "core"),
    [
        ("за расходники, получателя уточню", "за расходники"),
        ("Нет, стоп. за ремонт стойки", "за ремонт стойки"),
        ("за упаковку. Счёт получателя укажу отдельно", "за упаковку"),
        ("за картон, второй документ не нужен", "за картон"),
        ("за доставку, остальные детали дам дальше", "за доставку"),
        ("за ремонт витрины. Сумму скажу следующим сообщением", "за ремонт витрины"),
        ("Не облагается НДС, оплата по счёту 15", "Не облагается НДС, оплата по счёту 15"),
    ],
)
def test_purpose_core(raw: str, core: str) -> None:
    assert purpose_core(raw) == core


@pytest.mark.parametrize(
    "message",
    [
        "Повтори платёж ООО Лямбда за аренду, только поменяй месяц на декабрь",
        "повтори аренду лямбде, замени месяц на декабрь",
        "сделай как в прошлый раз лямбде, но вместо ноября — декабрь",
        "повтори платёж за аренду, измени месяц на декабрь",
        "Повтори Лямбде аренду, только месяц поменяй на декабрь",
    ],
)
def test_swap_month_keeps_contract(message: str) -> None:
    got = swap_month("Аренда офиса за ноябрь 2026 по договору аренды № 7 от 01.02.2026", message)
    assert got == "Аренда офиса за декабрь 2026 по договору аренды № 7 от 01.02.2026"


def test_no_swap_without_verb() -> None:
    assert swap_month("Аренда за ноябрь", "Повтори платёж Лямбде за аренду") == "Аренда за ноябрь"


@pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)
def test_garbage_not_in_purpose(tmp_path) -> None:
    """q121–122: «получателя уточню» — не назначение; после выбора получателя в документе только суть."""
    site = TzSite(tmp_path)
    with site.http:
        r = site.chat("Хочу подготовить перевод 700 рублей за расходники, получателя уточню.")
        beta = next(o["id"] for o in r["options"] if "Бета" in o["label"])
        done = site.chat("", session_id=r["session_id"], option_id=beta)
        assert done["kind"] == "confirmation_required", done["summary"]
        assert "получателя уточню" not in done["summary"]
        assert "«за расходники»" in done["summary"]

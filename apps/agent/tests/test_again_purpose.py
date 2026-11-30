"""Назначение «как в прошлый раз»: номер и дата прошлого счёта и сумма прошлого НДС в новый платёж не переходят."""

from __future__ import annotations

import pytest

from apps.agent.core.corrections import again_purpose, find, without_vat_sum


@pytest.mark.parametrize(
    ("was", "now"),
    [
        (
            "Оплата по счёту № Р-44 от 21.08.2026 за ремонт и настройку оборудования. В т. ч. НДС 20 % — 23,33 BYN",
            "Оплата за ремонт и настройку оборудования",
        ),
        ("Оплата за материалы, в том числе НДС 20% 16,67 руб.", "Оплата за материалы"),
        ("Доставка мебели по заявке. НДС 5,00", "Доставка мебели по заявке"),
        ("Оплата за обслуживание станков. Без НДС", "Оплата за обслуживание станков. Без НДС"),
        ("Оплата аренды склада, НДС 20 %", "Оплата аренды склада, НДС 20 %"),
        ("Оплата по счёту № 418", ""),  # кроме номера ничего нет — предлагать нечего
    ],
)
def test_purpose_for_a_new_payment(was: str, now: str) -> None:
    assert again_purpose(was) == now


def test_vat_sum_goes_away_only_with_the_sum() -> None:
    assert without_vat_sum("Аренда за ноябрь. В т. ч. НДС 20 % — 133,33 BYN") == "Аренда за ноябрь"
    assert without_vat_sum("Аренда за ноябрь. Без НДС") == "Аренда за ноябрь. Без НДС"
    assert without_vat_sum("Стол, НДС 20 %") == "Стол, НДС 20 %"


@pytest.mark.parametrize(
    ("said", "purpose"),
    [
        ("назначение не то, за доставку товара по договору 12", "за доставку товара по договору 12"),
        ("назначение неправильное: за ремонт станка", "за ремонт станка"),
        ("назначение поменяй на оплата за краску", "оплата за краску"),
        ("назначение: оплата за краску", "оплата за краску"),
    ],
)
def test_words_about_the_old_purpose_are_not_in_the_new_one(said: str, purpose: str) -> None:
    """Круг проверяющих 2: в платёжку попало «не то, за доставку товара по договору 12»."""
    fix = find(said, None, fresh=True)
    assert fix is not None and fix.purpose == purpose, fix


@pytest.mark.parametrize(
    ("words", "purpose"),
    [
        ("доставка мебели заказчикам", "Оплата за доставку мебели заказчикам"),
        ("доставку мебели", "Оплата за доставку мебели"),
        ("арэнду", "Оплата за аренду"),
        ("аренда склада", "Оплата за аренду склада"),
        ("ремонт станка", "Оплата за ремонт станка"),
        ("рога", "Оплата за рога"),
    ],
)
def test_purpose_is_written_without_mistakes(words: str, purpose: str) -> None:
    from apps.agent.core.expected import purpose_text

    assert purpose_text(words) == purpose

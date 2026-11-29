"""Суммы в тексте модели — в принятом виде «2 000,00 BYN» (класс К8 разбора корпуса 29.11; CLAUDE.md, п. 8).

Модель пишет «2000 BYN», «500 USD», «800 рублей». Числа уже сверены с фактами (Р-17), код меняет только запись:
разряды неразрывным пробелом, копейки, код валюты; белорусский рубль — BYN.
"""

from __future__ import annotations

import pytest

from apps.agent.explain.numbers import normalize_amounts

NB = " "


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("Остаток 2000 BYN.", f"Остаток 2{NB}000,00{NB}BYN."),
        ("Купите 500 USD по курсу банка", f"Купите 500,00{NB}USD по курсу банка"),
        ("Платёж на 800 рублей готов", f"Платёж на 800,00{NB}BYN готов"),
        ("Ушло 1 250 руб. на аренду", f"Ушло 1{NB}250,00{NB}BYN на аренду"),
        ("Платёж на 800 руб.", f"Платёж на 800,00{NB}BYN."),
        ("на 5 000 долларов", f"на 5{NB}000,00{NB}USD"),
        ("100 евро", f"100,00{NB}EUR"),
        ("1250,5 BYN", f"1{NB}250,50{NB}BYN"),
        (f"Итого 4{NB}870,40{NB}BYN", f"Итого 4{NB}870,40{NB}BYN"),
    ],
)
def test_amounts_are_shown_the_accepted_way(raw: str, shown: str) -> None:
    assert normalize_amounts(raw) == shown


@pytest.mark.parametrize(
    "text",
    # «4870.40 BYN» — машинная запись: её не переписываем, а отвергаем (Р-23, сценарий E-27)
    ["договор № 12 от 2026 года", "курс 3,2150 BYN", "на 25.11.2026", "платёж № 163", "3 счёта", "4870.40 BYN"],
)
def test_other_numbers_are_left_alone(text: str) -> None:
    assert normalize_amounts(text) == text

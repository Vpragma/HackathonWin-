"""Просьбы solo к мозгу (work/BRAIN-REQUESTS.md, 02.12 12:40–12:45): перенесённые из «Вежи» возможности банка из ТЗ
маршрут семи операций не перехватывает — справка, напоминание, проверка получателя по УНП, кредит, пакет услуг доходят
до своих операций и без модели. Каждая просьба — фраза и перефразировки; рядом — что семь операций ТЗ слышат по-прежнему.
"""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


def ops_and_text(tmp_path: Path, phrase: str) -> tuple[list[str], str]:
    s = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        r = s.chat(phrase)
    text = "\n".join([r.get("summary") or "", *((r.get("view") or {}).get("more_text") or [])])
    return [st.get("operation") for st in r.get("steps") or []], text.replace(" ", " ")


@pytest.mark.parametrize(
    "phrase",
    [
        "Нужна справка об остатке на счёте",
        "справка о наличии счёта",
        "нужна справка из банка об остатке",
        "закажи справку об остатках",
        "мне справка нужна для тендера, об остатке на счету",
        "сделай справку об отсутствии задолженности",
    ],
)
def test_certificate_is_not_balance(tmp_path, phrase: str) -> None:
    ops, text = ops_and_text(tmp_path, phrase)
    assert "create_certificate_request" in ops, (phrase, ops, text)
    assert "tz_money" not in ops, (phrase, ops)


@pytest.mark.parametrize(
    "phrase",
    [
        "Напомни заплатить налог 20 декабря",
        "напомни оплатить налог 20 декабря",
        "напомни мне заплатить налог двадцатого декабря",
        "Напомни заплатить единый налог 20.12",
        "поставь напоминание заплатить налог 20 декабря",
        "напомни перечислить взносы в ФСЗН 25 декабря",
    ],
)
def test_reminder_is_not_payment(tmp_path, phrase: str) -> None:
    ops, text = ops_and_text(tmp_path, phrase)
    assert "create_reminder" in ops, (phrase, ops, text)
    assert "tz_payment" not in ops and "create_payment_draft" not in ops, (phrase, ops)
    assert "платежей в бюджет" not in text, (phrase, text)


@pytest.mark.parametrize(
    "phrase",
    [
        "Проверь получателя УНП 191234567",
        "проверь контрагента с УНП 191234567",
        "проверь получателя, УНП 191234567",
        "Проверь поставщика УНП: 191234567",
        "проверить контрагента унп 191234567",
    ],
)
def test_payee_check_by_unp(tmp_path, phrase: str) -> None:
    ops, text = ops_and_text(tmp_path, phrase)
    assert "check_payee" in ops, (phrase, ops)
    assert "«УНП»" not in text, (phrase, text)
    assert "191234567" in text or "Не нашёл" not in text, (phrase, text)


@pytest.mark.parametrize(
    "phrase",
    [
        "Когда следующий платёж по кредиту?",
        "сколько платить по кредиту в декабре",
        "Сколько осталось по кредиту?",
        "когда платить кредит",
        "ближайший платёж по кредиту какой",
        "какой у меня платёж по кредиту в этом месяце",
    ],
)
def test_loan_is_not_my_payments(tmp_path, phrase: str) -> None:
    ops, text = ops_and_text(tmp_path, phrase)
    assert "get_loan_info" in ops, (phrase, ops, text)
    assert "tz_payments" not in ops, (phrase, ops)


@pytest.mark.parametrize("phrase", ["Смени пакет на Бизнес", "смени тарифный пакет на Бизнес", "перейди на пакет Бизнес"])
def test_tariff_without_payment_batch(tmp_path, phrase: str) -> None:
    ops, text = ops_and_text(tmp_path, phrase)
    assert "change_tariff_plan" in ops, (phrase, ops, text)
    assert "пакета платежей" not in text, (phrase, text)


@pytest.mark.parametrize(
    ("phrase", "op"),
    [
        ("Сколько у меня денег?", "tz_money"),
        ("остаток на счетах", "tz_money"),
        ("напомни, сколько я заплатил Гамме в ноябре", "tz_payments"),
        ("Найди последний платёж Альфе", "tz_payments"),
    ],
)
def test_seven_operations_still_heard(tmp_path, phrase: str, op: str) -> None:
    ops, _ = ops_and_text(tmp_path, phrase)
    assert op in ops, (phrase, ops)

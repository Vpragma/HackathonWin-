"""Два дела в одной фразе: документ и вопрос, вопрос и вопрос (карта покрытия, живой круг c1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.core import second
from apps.agent.tests.test_dialog_state import make_service


@pytest.mark.parametrize(
    ("said", "ops"),
    [
        ("Нужно перевести 148 Бондарю за ремонт. И подскажите, сколько денег сейчас на счёте.", ["get_balances"]),
        ("заплати ковалёву 800 за аренду и остаток на счёте", ["get_balances"]),
        ("переведи себе 90 на карту и ещё подскажите мои реквизиты", ["get_my_requisites"]),
        ("хватит ли мне денег до конца декабря? и пришлите мои реквизиты", ["forecast_balance", "get_my_requisites"]),
        ("какие документы не подписаны и сколько денег на счёте?", ["get_document_status", "get_balances"]),
        ("напомни завтра позвонить, и какой курс доллара", ["get_fx_rates"]),
        ("заплати ковалёву 800 за аренду", []),
        ("сколько ушло денег на аренду", []),
        ("сколько денег я потратил в октябре", []),
        ("переведи 100, если хватит денег на счёте", []),
    ],
)
def test_second_question_is_seen(said: str, ops: list[str]) -> None:
    assert [c.name for c in second.asks(said)] == ops


@pytest.mark.parametrize(
    ("said", "parts"),
    [
        ("Заплати Белмебельсервису 100 за доставку. И сколько денег сейчас на счёте?", ["100,00", "4 870,40"]),
        ("Заплати Ковалёву 800 за аренду и остаток на счёте", ["800,00", "4 870,40"]),
    ],
)
def test_document_and_question_are_both_answered(tmp_path: Path, said: str, parts: list[str]) -> None:
    s = make_service(tmp_path)
    with s.client:
        r = s.chat(said)
        text = r["summary"].replace(chr(0xA0), " ")
        assert r["kind"] == "confirmation_required" and all(p in text for p in parts), text


def test_question_next_to_a_question(tmp_path: Path) -> None:
    s = make_service(tmp_path)
    with s.client:
        r = s.chat("какие счета надо оплатить и сколько денег на счёте?")
        text = r["summary"].replace(chr(0xA0), " ")
        assert r["kind"] == "answer" and "1 250,00" in text and "4 870,40" in text, text
        assert not r["pending_actions"]


@pytest.mark.parametrize("said", ["Заплати Ковалёву 800 за аренду", "сколько денег на счёте", "какие счета оплатить"])
def test_single_request_is_not_doubled(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        r = s.chat(said)
        assert r["summary"].count("Расчётный счёт BYN: доступно") <= 1, r["summary"]

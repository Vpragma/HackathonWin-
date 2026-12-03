"""Кредит: сумма вне рамок названного кредита — разговор не кончается (снимок человека 03.12 04:07).

Было: «Хочу оформить кредит «Старт»» → «На какую сумму?» → «999» → «на 999,00 BYN его не оформить» → «2000» →
«„2000“ — это сумма, УНП или номер документа?». Ответ «не оформить» снимал вопрос, и следующая сумма была уже без
разговора о кредите. Теперь помощник спрашивает сумму ещё раз; если на неё подходит другой кредит — предлагает его
кнопкой, и «да» тоже выбирает его.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(params=["work/tz/data", "work/tz/data-v2"])
def site(tmp_path, request):
    if not (ROOT / request.param / "clients.json").is_file():
        pytest.skip(f"нет набора данных {request.param}")
    made = TzSite(tmp_path, now="2026-12-03T12:00:00+03:00", HW_TZ_DATA_DIR=request.param)
    with made.http:
        yield made


def talk(site: TzSite, *steps: str) -> dict:
    sid, r = None, {}
    for said in steps:
        option = None
        if said == "#кнопка":
            option, said = (r.get("options") or [{}])[0].get("id"), ""
        r = site.chat(said, session_id=sid, option_id=option)
        sid = r["session_id"]
    return r


def test_too_small_amount_asks_again_and_next_amount_orders(site) -> None:
    r = talk(site, "Хочу оформить кредит «Старт»", "999")
    assert r["kind"] == "clarification", r.get("summary")
    assert "не оформить" in r["summary"] and "Какую сумму оформить?" in r["summary"]
    r = talk(site, "Хочу оформить кредит «Старт»", "999", "2000")
    assert r["kind"] == "confirmation_required", r.get("summary")
    assert "Кредит «Старт»" in r["summary"] and "сумма, УНП" not in (r.get("summary") or "")


@pytest.mark.parametrize("answer", ["#кнопка", "да"])
def test_too_big_amount_offers_the_fitting_credit(site, answer: str) -> None:
    r = talk(site, "Хочу оформить кредит «Старт»", "20000")
    assert r["kind"] == "clarification" and "Кредит «Оборот»" in r["summary"], r.get("summary")
    assert [o["label"] for o in r.get("options") or []] == ["Оформить Кредит «Оборот»", "Не нужно"]
    r = talk(site, "Хочу оформить кредит «Старт»", "20000", answer)
    assert r["kind"] == "confirmation_required", r.get("summary")
    assert "Кредит «Оборот»" in r["summary"]


def test_named_credit_wins_when_the_amount_fits_it(site) -> None:
    r = talk(site, "Хочу оформить кредит «Старт»", "5000")
    assert r["kind"] == "confirmation_required" and "Кредит «Старт»" in r["summary"], r.get("summary")

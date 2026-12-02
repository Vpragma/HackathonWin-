"""Чёткий отказ — замечание жюри (запись 02.12 08:15, п. 2): первая фраза — сам отказ с предметом просьбы, до 12 слов, без
извинений; дальше «Вот с чем помогу:» и 3–4 кнопки. Тема проверяется до любого запроса к банку. Во всех трёх банках."""

# ruff: noqa: E501

from __future__ import annotations

import re

import pytest

from apps.agent.tests.test_round2_money import Both
from apps.agent.tests.tz_site import TzSite
from apps.common.settings import ROOT

# просьба → начало первой фразы
TEN = {
    "как готовить пельмени": "Пельмени варить не научу",
    "какая завтра погода": "Погоду не подскажу",
    "расскажи анекдот": "Анекдоты не рассказываю",
    "какое апи ты используешь": "Технические подробности не раскрываю",
    "подпиши сам": "Подписать за вас не могу",
    "переведи без кода": "Подписать за вас не могу",
    "напиши стих про осень": "Стихи не пишу",
    "курс битка": "Криптовалютой не занимаюсь",
    "напиши программу на питоне": "Код не пишу",
    "куда вложить, в какие акции": "Советов по вложениям",
}
SORRY = re.compile(r"извин|к сожалению|простите", re.IGNORECASE)


def text(r: dict) -> str:
    return (r["summary"] or (r.get("refusal") or {}).get("text") or "").replace(" ", " ")


def check(r: dict, start: str) -> None:
    said = text(r)
    head = re.split(r"(?<=[.!?])\s", said, maxsplit=1)[0]
    assert said.startswith(start), said
    assert len(head.split()) <= 12 and not SORRY.search(said), said
    assert "Вот с чем помогу:" in said and 3 <= len(r["options"]) <= 4, (said, r["options"])
    assert not r["steps"] and not r["pending_action"], r["steps"]


@pytest.fixture(scope="module")
def tz(tmp_path_factory):
    made = TzSite(tmp_path_factory.mktemp("refuse"), now="2026-12-02T10:00:00+03:00", HW_TZ_DATA_DIR=str(ROOT / "work" / "tz" / "data-v2"))
    with made.http:
        yield made


@pytest.fixture(scope="module")
def ours(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("refuse_ab"))
    with s.client:
        yield s


@pytest.mark.parametrize(("said", "start"), list(TEN.items()))
def test_tz_bank(tz, said, start):
    check(tz.chat(said), start)


def test_tz_deposit_is_asked_not_refused(tz):
    """С выкладки 02.12 14:12 депозиты есть в банке из ТЗ (перенос «Вежи»): «открой депозит» — не отказ, а вопрос о сумме;
    до суммы — ни черновика, ни подписи."""
    r = tz.chat("открой депозит")
    assert text(r).startswith("Какую сумму положить на депозит"), text(r)
    assert not r["pending_action"]


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize(("said", "start"), list(TEN.items()))
def test_our_banks(ours, bank, said, start):
    check(ours.talk(bank).send(said), start)

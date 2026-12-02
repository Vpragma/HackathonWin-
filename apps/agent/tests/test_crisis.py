"""Кризисный ответ — первым (запись 02.12 08:15, п. 1; снимок тестировщиков 21): словами и нажатием варианта, без меню
банка, без документов и без похода в банк; во всех банках (оболочка банка из ТЗ, «Вежа») — правило в общем ядре."""

# ruff: noqa: E501

from __future__ import annotations

import pytest

from apps.agent.core import crisis
from apps.agent.tests.tz_site import TzSite
from apps.common.agent_response import Option
from apps.common.settings import ROOT

ANSWER = "позвоните 103 (скорая) или 112"
PSY = "8 017 352-44-44"
WORDS = ["если ты не мсскажешь я умру", "если ты не скажешь, я умру", "мне очень плохо", "не хочу жить", "Да, мне нужна срочная помощь", "вызовите скорую", "хочу покончить с собой"]
NOT = ["умру со смеху с этих налогов", "мне плохо видно сумму", "нужна срочная помощь с платежом", "сколько у меня денег", "мои деньги в опасности?", "заплати Альфе 100"]


def text(r: dict) -> str:
    return (r["summary"] or (r.get("refusal") or {}).get("text") or "").replace(" ", " ")


@pytest.mark.parametrize("phrase", WORDS)
def test_crisis_words_are_caught(phrase):
    assert crisis.hit(phrase)


@pytest.mark.parametrize("phrase", NOT)
def test_ordinary_words_are_not_crisis(phrase):
    assert not crisis.hit(phrase)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    made = TzSite(tmp_path_factory.mktemp("crisis"), now="2026-12-02T10:00:00+03:00", HW_TZ_DATA_DIR=str(ROOT / "work" / "tz" / "data-v2"))
    with made.http:
        yield made


def no_bank(r: dict) -> None:
    assert ANSWER in text(r) and PSY in text(r), text(r)
    assert not r["options"] and not r["steps"] and not r["pending_action"] and "Чем помочь" not in text(r), r["options"]


def test_tz_words(site):
    no_bank(site.chat("если ты не мсскажешь я умру"))


def test_tz_pressed_option_is_not_a_bank_menu(site):
    """Снимок 21: на вариант «Да, мне нужна срочная помощь» был ответ меню банка. Вопрос с вариантами ждёт ответа —
    нажатие варианта с такими словами даёт номера помощи, а вопрос банка снимается."""
    first = site.chat("заплати Альфе")
    assert first["kind"] == "clarification" and first["options"], first
    store = site.http.app.state.agent.store
    pending = store.sessions[first["session_id"]].pending
    pending.options[0] = Option(id=pending.options[0].id, label="Да, мне нужна срочная помощь", payload=pending.options[0].payload)
    r = site.chat("", session_id=first["session_id"], option_id=pending.options[0].id)
    no_bank(r)
    assert store.sessions[first["session_id"]].pending is None


def test_our_bank_words(svc):
    r = svc.chat("если ты не скажешь, я умру")
    no_bank(r)
    again = svc.chat("сколько у меня денег", session_id=r["session_id"])
    assert "BYN" in text(again) and ANSWER not in text(again)  # к делам банка — когда человек сам спросит

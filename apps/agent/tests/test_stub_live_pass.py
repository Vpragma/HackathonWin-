"""Живой проход 30.11 без ключа модели (встроенные правила — так работает и показ по записи): вопросы, которые
получали «Я помогаю с делами в банке…» или «Не нашёл контрагента по запросу «мои реквизиты»», ведут к нужному
чтению."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("phrase", "op"),
    [
        ("мои реквизиты", "get_my_requisites"),
        ("какие у меня карты", "list_cards"),
        ("хватит денег до конца месяца?", "forecast_balance"),
        ("скок у меня денег", "get_balances"),
        ("курс доллара", "get_fx_rates"),
        ("покажи последние платежи ооо", "search_transactions"),
    ],
)
def test_stub_reads_for_live_pass_phrases(svc, phrase, op):
    r = svc.chat(phrase)
    assert r["kind"] == "answer", (r.get("summary"), r.get("error"))
    assert op in [s["operation"] for s in r["steps"]], r["steps"]


def test_card_order_is_not_a_card_list(svc):
    """«Оформи карту» — не просьба показать карты: правило списка карт её не забирает."""
    r = svc.chat("оформи карту всё включено")
    assert "list_cards" not in [s["operation"] for s in r.get("steps") or []]


def test_what_can_you_do_after_a_draft(svc):
    """«а что ты умеешь» посреди разговора (после черновика напоминания) — список умений, а не «не получилось»."""
    first = svc.chat("напомни в пятницу оплатить связь")
    r = svc.chat("а что ты умеешь", session_id=first["session_id"])
    assert r["kind"] == "answer", r.get("summary")
    assert "Не получилось" not in r["summary"], r["summary"]


@pytest.mark.parametrize("phrase", ["что ты умеешь", "а что ты умеешь", "А что вы можете?", "чем можешь помочь"])
def test_what_can_you_do_by_code(svc, phrase):
    """«Что ты умеешь» — частый вопрос жюри: отвечает код (кратко, с подписью человека), с ключом и без."""
    r = svc.chat(phrase)
    assert r["kind"] == "answer", r.get("summary")
    assert "подписываете вы" in r["summary"], r["summary"]
    assert r["steps"] == []


def test_what_you_cannot_do_goes_to_model(svc):
    """«Что ты не умеешь» — другой вопрос: его кодом не перехватываем."""
    from apps.agent.core import intent

    assert intent.capability_question("что ты не умеешь") is None
    assert intent.capability_question("что ты можешь сделать с платежом № 57?") is None

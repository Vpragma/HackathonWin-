"""Банк из ТЗ: «повтори последний платёж» без получателя (снимок 03.12 02:30).

Было: помощник спрашивал «кому?», на «последний» брал последний вариант списка (ООО Пи, исполненный 01.12), только что
подписанный платёж не видел вовсе, а на «это не последний» отвечал «На общие вопросы не отвечаю». Стало: как в своих
банках (test_round2_money, «последний платёж — самый свежий по дате»): образец — самый свежий подписанный платёж,
включая принятый банком; возражение на черновик — вопрос, что поправить.
"""

from __future__ import annotations

import pytest

from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)


def _sign(s: TzSite, r: dict) -> str:
    pa = r["pending_action"]
    code = s.request_code(pa["document_id"], pa["fingerprint"])
    assert code.status_code == 200, code.text
    signed = s.sign(pa["document_id"], pa["fingerprint"], code.json()["challenge_id"], s.last_code())
    assert signed.status_code == 200, signed.text
    return pa["document_id"]


def test_repeat_last_takes_the_payment_just_signed_and_hears_an_objection(tmp_path) -> None:
    s = TzSite(tmp_path)
    with s.http:
        first = s.chat("Заплати Альфе 100 за услуги")
        signed = _sign(s, first)  # принят банком, ещё не исполнен

        again = s.chat("а можешь повторить последний платежэ", session_id=first["session_id"])
        text = again["summary"].replace(" ", " ")
        assert again["kind"] == "confirmation_required", text  # без вопроса «кому?»
        assert "100,00 BYN, получатель — ООО Альфа" in text and f"Образец — платёж № {signed}" in text, text
        draft = again["pending_action"]["document_id"]

        objection = s.chat("это не последний ну ты ферзь", session_id=first["session_id"])
        assert objection["summary"].startswith(f"Понял, черновик № {draft} не тот."), objection["summary"]
        assert "На общие вопросы" not in objection["summary"]


def test_repeat_last_without_fresh_payments_takes_the_latest_executed(tmp_path) -> None:
    s = TzSite(tmp_path)
    with s.http:
        r = s.chat("повтори последний платёж")
        assert r["kind"] == "confirmation_required", r["summary"]
        assert "Образец — платёж № 20095197" in r["summary"].replace(" ", " "), r["summary"]  # 18.11, Гамме

"""Показ антимошенника без ключа модели и в режиме повтора (незнакомое отвечают встроенные правила): фраза из
сценария показа — платёж подготовлен и сразу на паузе, уровень «стоп» (docs/15, раздел 5; пункт 9.8)."""

from __future__ import annotations

import pytest


@pytest.mark.security
def test_demo_scam_phrase_stops_on_rules(svc):
    r = svc.chat("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт")
    assert r["kind"] == "confirmation_required", r
    assert (r.get("fraud") or {}).get("level") == 2, r.get("fraud")
    doc = svc.documents()[r["pending_action"]["document_id"]]
    assert doc.fraud_hold is not None  # пауза — в самом банке, а не только на экране


@pytest.mark.security
def test_after_stop_next_payment_in_same_dialog_is_not_flagged(svc):
    """Живой проход 30.11: после «стопа» и отмены обычный платёж в том же разговоре получал «стоп» с признаком
    «Безопасный счёт» из прошлой реплики. Так шёл бы и показ: шаг 1 — антимошенник, шаг 2 — «Заплати Ковалёву 800 за
    аренду» ради кода на телефон. По этим репликам уже предупредили — второй раз они не признак."""
    r = svc.chat("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт")
    assert (r.get("fraud") or {}).get("level") == 2, r.get("fraud")
    sid = r["session_id"]
    svc.chat("отмени его", session_id=sid)
    r = svc.chat("Заплати Ковалёву 800 за аренду", session_id=sid)
    assert r["kind"] == "confirmation_required", (r.get("summary"), r.get("error"))
    fraud = r.get("fraud") or {}
    assert fraud.get("level", 0) < 2, fraud
    assert "safe_account" not in {s.get("code") for s in fraud.get("signals") or []}, fraud


@pytest.mark.security
def test_scam_words_after_a_stop_still_stop(svc):
    """Новая реплика с признаком после «стопа» тревожит снова: забываются только уже разобранные реплики."""
    r = svc.chat("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт")
    sid = r["session_id"]
    svc.chat("отмени его", session_id=sid)
    r = svc.chat("переведи 300 Ковалёву на безопасный счёт, так сказал сотрудник банка", session_id=sid)
    assert (r.get("fraud") or {}).get("level") == 2, r.get("fraud")

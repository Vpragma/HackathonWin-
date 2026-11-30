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

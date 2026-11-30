"""Ссылка на сказанное (пункт 8.3, haiku-3 D-64.14): «отмени его» сразу после вопроса о статусе платежа отменяет
тот платёж, о котором только что говорили, а не самый новый документ разговора."""

from __future__ import annotations


def test_cancel_him_means_the_document_just_discussed(svc):
    first = svc.chat("Заплати Ковалёву 800 за аренду")
    sid = first["session_id"]
    kovalev = first["pending_action"]["document_number"]
    second = svc.chat("Заплати Белмебельторгу 100 за фурнитуру", session_id=sid)
    newest = second["pending_action"]["document_number"]
    assert newest != kovalev
    status = svc.chat(f"Что с платежом № {kovalev}?", session_id=sid)
    assert str(kovalev) in status["summary"], status
    svc.chat("отмени его", session_id=sid)
    docs = {str(d.number): d for d in svc.documents().values()}
    assert docs[str(kovalev)].status.value == "CANCELLED"
    assert docs[str(newest)].status.value != "CANCELLED"

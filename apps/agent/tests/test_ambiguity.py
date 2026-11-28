"""Неоднозначности решает код, а не догадка (BUG-012, docs/03 §7): две суммы через «или», «оплати его»."""

from __future__ import annotations

from apps.common.money import normalize_spaces


def test_two_amounts_with_or_is_a_question_not_a_guess(svc):
    before = len(svc.documents())
    resp = svc.chat("Заплати Ковалёву 800 или 900 за аренду, не помню сколько")
    assert resp["kind"] == "clarification", resp
    labels = [normalize_spaces(o["label"]) for o in resp["options"]]
    assert labels[:2] == ["800,00 BYN", "900,00 BYN"] and labels[-1] == "Другая сумма", labels
    assert len(labels) == 3  # «как в прошлый раз 800» не повторяет вариант 800
    assert resp["pending_action"] is None and len(svc.documents()) == before

    chosen = svc.chat(session_id=resp["session_id"], option_id="o2")
    assert chosen["kind"] == "confirmation_required", chosen
    doc = svc.documents()[chosen["pending_action"]["document_id"]]
    assert str(doc.amount) == "900.00"


def test_pay_it_after_unpaid_invoices_takes_that_supplier_and_invoice(svc):
    first = svc.chat("Какие счета от Белмебельторга не оплачены?")
    assert first["kind"] == "answer"
    resp = svc.chat("Оплати его", session_id=first["session_id"])
    assert resp["kind"] in ("confirmation_required", "clarification"), resp
    if resp["kind"] == "confirmation_required":
        doc = svc.documents()[resp["pending_action"]["document_id"]]
        assert "Белмебельторг" in doc.payee.name and doc.fields.invoice_id

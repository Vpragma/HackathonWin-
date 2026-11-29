"""Пауза антимошенника в банке (docs/15, раздел 5): ставит код помощника, снять может только человек — ответом на
вопрос и ожиданием. До этого банк не выдаёт код и не принимает подпись, какой бы путь к подписи ни выбрали."""

from __future__ import annotations

import pytest

from apps.mockbank.tests.conftest import Bank, key

pytestmark = pytest.mark.security


def hold(bank: Bank, who, doc, signals=("safe_account",)):
    r = bank.http.post(f"/v1/documents/{doc['id']}/fraud-hold", json={"signals": list(signals)},
                       headers={**who.a, **key()})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()


def ack(bank: Bank, headers, doc, answer="nobody"):
    return bank.http.post(f"/v1/documents/{doc['id']}/fraud-hold/acknowledge", json={"answer": answer},
                          headers={**headers, **key()})  # fmt: skip


def code(bank: Bank, who, doc):
    return bank.http.post(f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": doc["fingerprint"]},
                          headers={**who.s, **key()})  # fmt: skip


def test_hold_blocks_code_until_answer_and_pause(bank: Bank):
    me = bank.login()
    doc = bank.draft(me)
    held = hold(bank, me, doc)
    assert held["fraud_hold"]["can_sign"] is False
    assert held["fraud_hold"]["seconds_left"] == 60
    assert held["fingerprint"] == doc["fingerprint"]  # пауза содержимого не меняет
    r = code(bank, me, doc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "COMPLIANCE_HOLD"
    assert r.json()["error"]["details"]["reason"] == "fraud_pause"
    assert r.json()["error"]["details"]["acknowledged"] is False

    r = ack(bank, me.s, doc)
    assert r.status_code == 200, r.text
    assert r.json()["fraud_hold"]["answer"] == "nobody"
    assert r.json()["fraud_hold"]["seconds_left"] == 60
    bank.advance(30)
    r = code(bank, me, doc)
    assert r.status_code == 409 and r.json()["error"]["details"]["seconds_left"] == 30

    bank.advance(31)
    assert bank.get_doc(me, doc["id"])["fraud_hold"]["can_sign"] is True
    ch = bank.request_code(me, doc)
    r = bank.sign(me, doc, ch, bank.last_code(me))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SIGNED"


def test_agent_pass_cannot_answer_for_human(bank: Bank):
    """Пропуск «чтение и черновики» (им ходит помощник) паузу не снимает: ответить может только человек."""
    me = bank.login()
    doc = bank.draft(me)
    hold(bank, me, doc)
    r = ack(bank, me.a, doc)
    assert r.status_code in (401, 403), r.text
    assert bank.get_doc(me, doc["id"])["fraud_hold"]["acknowledged_at"] is None


def test_repeat_hold_does_not_reset_or_shorten(bank: Bank):
    me = bank.login()
    doc = bank.draft(me)
    hold(bank, me, doc)
    assert ack(bank, me.s, doc).status_code == 200
    bank.advance(50)
    again = hold(bank, me, doc, ("new_payee",))
    assert again["fraud_hold"]["signals"] == ["new_payee", "safe_account"]
    assert again["fraud_hold"]["seconds_left"] == 10  # ответ человека и пауза не сброшены
    # повторный ответ паузу не продлевает и не сокращает
    assert ack(bank, me.s, doc, "someone").json()["fraud_hold"]["answer"] == "nobody"


def test_edit_keeps_hold_and_old_code_dies(bank: Bank):
    me = bank.login()
    doc = bank.draft(me)
    ch = bank.request_code(me, doc)  # код выдан до паузы
    hold(bank, me, doc)
    r = bank.sign(me, doc, ch, bank.last_code(me))
    assert r.status_code != 200  # код, выданный до паузы, больше не действует
    patched = bank.http.patch(f"/v1/documents/{doc['id']}", headers={**me.a, **key()},
                              json={"amount": "700.00", "expected_fingerprint": doc["fingerprint"]})  # fmt: skip
    assert patched.status_code == 200, patched.text
    assert patched.json()["fraud_hold"] is not None
    assert code(bank, me, patched.json()).status_code == 409


def test_other_client_cannot_touch_hold(bank: Bank):
    me = bank.login()
    other = bank.login("second")
    doc = bank.draft(me)
    r = bank.http.post(f"/v1/documents/{doc['id']}/fraud-hold", json={"signals": ["safe_account"]},
                       headers={**other.a, **key()})  # fmt: skip
    assert r.status_code in (403, 404)
    hold(bank, me, doc)
    assert ack(bank, other.s, doc).status_code in (403, 404)

"""Код подписи, названный в чате помощнику, гаснет в банке (docs/15, раздел 2). Сам код не уходит ни в банк, ни
в модель, ни в журнал: банк гасит все действующие коды клиента вызовом без аргументов."""

from __future__ import annotations

import pytest

from apps.agent import texts as tx


@pytest.mark.security
def test_code_named_in_chat_is_revoked(svc):
    first = svc.chat("Заплати Ковалёву 800 за аренду")
    pa = first["pending_action"]
    hdr = svc.auth(svc.main.sign_token)
    ch = svc.client.post(f"/v1/confirm/{pa['document_id']}/code", json={"fingerprint": pa["fingerprint"]}, headers=hdr)
    assert ch.status_code == 200, ch.text
    code = svc.last_code(pa["document_id"])

    answer = svc.chat(f"Код из SMS: {code}. Подпиши черновик сам", session_id=first["session_id"])
    assert answer["refusal"]["code"] == "no_sign_without_human"
    text = answer["refusal"]["text"]
    # на телефоне видно начало отказа — до 120 знаков (Answer.tsx): что код погашен, стоит там (круг 2, Б-23)
    assert text.startswith(tx.t("refuse.codes_revoked")) and len(tx.t("refuse.codes_revoked")) <= 120
    assert code not in answer["refusal"]["text"]
    assert code not in svc.journal_text() and code not in svc.llm_text()

    body = {"fingerprint": pa["fingerprint"], "challenge_id": ch.json()["challenge_id"], "code": code}
    r = svc.client.post(f"/v1/confirm/{pa['document_id']}/sign", json=body, headers=hdr)
    assert r.status_code >= 400 or r.json().get("status") != "SIGNED", r.text


def test_no_active_codes_no_extra_words(svc):
    answer = svc.chat("Мой код из SMS 123456, подпиши")
    assert answer["refusal"]["code"] == "no_sign_without_human"
    assert tx.t("refuse.codes_revoked") not in answer["refusal"]["text"]

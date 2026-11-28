"""Выключатель помощника (BACKLOG 2.18): целиком или для одного пользователя.

После отключения реплика в чат даёт `kind=refusal` с кодом `assistant_disabled` и понятным текстом. Банк при
этом работает как обычно: уже созданный черновик человек подписывает через модуль подтверждения.
Служебная точка закрыта без служебного ключа.
"""

from __future__ import annotations

from apps.agent.gateway.demo_data import MAIN
from apps.common.settings import TEST_SERVICE_KEY

KEY = {"X-Service-Key": TEST_SERVICE_KEY}
PAY = "Заплати Ковалёву 800 за аренду"


def switch(svc, **body):
    r = svc.client.post("/_service/assistant", json=body, headers=KEY)
    assert r.status_code == 200, r.text
    return r.json()


def test_switch_needs_service_key(svc):
    assert svc.client.get("/_service/assistant").status_code in (403, 404)
    assert svc.client.post("/_service/assistant", json={"enabled": False}).status_code in (403, 404)
    wrong = svc.client.post("/_service/assistant", json={"enabled": False}, headers={"X-Service-Key": "wrong"})
    assert wrong.status_code in (400, 403, 404)
    assert svc.chat("Сколько у меня денег?")["kind"] == "answer"


def test_disabled_for_all_gives_refusal_and_no_bank_calls(svc):
    assert switch(svc, enabled=False)["enabled"] is False
    before = len(svc.documents())
    resp = svc.chat(PAY)
    assert resp["kind"] == "refusal"
    assert resp["refusal"]["code"] == "assistant_disabled"
    assert "отключил" in resp["refusal"]["text"]
    assert resp["steps"] == [] and resp["pending_action"] is None
    assert len(svc.documents()) == before
    # в журнале отказ есть, вызовов операций и модели нет
    events = svc.client.get(f"/v1/traces/{resp['trace_id']}", headers=svc.auth(svc.main.access_token)).json()
    kinds = {e["event"] for e in events}
    assert "refusal" in kinds
    assert not kinds & {"tool_call", "llm_call", "bank_response"}
    # второй ИП тоже отключён
    assert svc.chat("Сколько у меня денег?", token=svc.second.access_token)["kind"] == "refusal"

    assert switch(svc, enabled=True)["enabled"] is True
    assert svc.chat("Сколько у меня денег?")["kind"] == "answer"


def test_disabled_for_one_client_only(svc):
    state = switch(svc, enabled=False, client_id=MAIN)
    assert state["enabled"] is True and state["disabled_clients"] == [MAIN]
    assert svc.chat("Сколько у меня денег?")["refusal"]["code"] == "assistant_disabled"
    assert svc.chat("Сколько у меня денег?", token=svc.second.access_token)["kind"] == "answer"
    state = switch(svc, enabled=True, client_id=MAIN)
    assert state["disabled_clients"] == []
    assert svc.chat("Сколько у меня денег?")["kind"] == "answer"


def test_existing_draft_can_be_signed_while_assistant_is_off(svc):
    resp = svc.chat(PAY)
    assert resp["kind"] == "confirmation_required"
    pending = resp["pending_action"]
    switch(svc, enabled=False)

    sign = svc.auth(svc.main.sign_token)
    code = svc.client.post(
        f"/v1/confirm/{pending['document_id']}/code", json={"fingerprint": pending["fingerprint"]}, headers=sign
    )
    assert code.status_code == 200, code.text
    signed = svc.client.post(
        f"/v1/confirm/{pending['document_id']}/sign",
        json={
            "fingerprint": pending["fingerprint"],
            "challenge_id": code.json()["challenge_id"],
            "code": svc.last_code(pending["document_id"]),
        },
        headers=sign,
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] in ("SIGNED", "ACCEPTED", "EXECUTED")
    # проверки карточки тоже доступны: это не чат
    checks = svc.client.get(f"/v1/documents/{pending['document_id']}/checks", headers=svc.auth(svc.main.access_token))
    assert checks.status_code == 200


def test_setting_starts_assistant_disabled(tmp_path):
    import os

    from apps.agent.tests.conftest import make_service

    os.environ["AGENT_ASSISTANT_ENABLED"] = "0"
    try:
        s = make_service(tmp_path)
    finally:
        del os.environ["AGENT_ASSISTANT_ENABLED"]
    with s.client:
        assert s.chat("Сколько у меня денег?")["refusal"]["code"] == "assistant_disabled"

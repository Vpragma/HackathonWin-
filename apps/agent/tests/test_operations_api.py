"""POST /v1/operations/{name} (пункт 4.10): прямой вызов операции внешней программой — канал MCP.

Операция идёт через то же ядро, что и в чате: границы, проверки, журнал. Модели в таком ходе нет вовсе.
Черновик встаёт в ту же очередь на подпись, в документе записано, откуда он пришёл. Подписи и исполнения
среди операций нет.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.agent.tests.conftest import Service, make_service


@pytest.fixture
def svc(tmp_path: Path) -> Iterator[Service]:
    s = make_service(tmp_path)
    with s.client:
        yield s


def call(s: Service, name: str, arguments: dict | None = None, token: str | None = None, **extra):
    body = {"arguments": arguments or {}, **extra}
    return s.client.post(f"/v1/operations/{name}", json=body, headers=s.auth(token or s.main.access_token))


def events(s: Service, trace_id: str) -> list[dict]:
    r = s.client.get(f"/v1/traces/{trace_id}", headers=s.auth(s.main.access_token))
    assert r.status_code == 200, r.text
    data = r.json()
    return data["events"] if isinstance(data, dict) else data


def test_read_operation_answers_from_bank_without_any_model(svc: Service) -> None:
    r = call(svc, "get_balances")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "answer" and "4 870,40" in body["summary"]
    assert body["summary_source"] == "template"  # итог собрал код: модели в этом ходе не было
    kinds = [e["event"] for e in events(svc, body["trace_id"])]
    assert "bank_response" in kinds and "llm_call" not in kinds


def test_draft_from_external_program_waits_for_the_human_in_the_same_queue(svc: Service) -> None:
    args = {"counterparty_id": "cp_kovalev", "amount": "800", "purpose": "Оплата за аренду"}
    r = call(svc, "create_payment_draft", args)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "confirmation_required", body["summary"]
    doc = svc.documents()[body["pending_action"]["document_id"]]
    assert doc.status == "DRAFT" and doc.created_via == "mcp" and f"{doc.amount:.2f}" == "800.00"
    assert body["checks"], "проверки перед подписью те же, что в чате"
    # в журнале хода — кто и что попросил: внешняя программа, операция и её аргументы
    first = events(svc, body["trace_id"])[0]
    assert first["event"] == "user_message" and first["channel"] == "mcp"


@pytest.mark.security
@pytest.mark.parametrize("name", ["sign_document", "request_signature_code", "execute_payment", "confirm", "sign"])
def test_there_is_no_operation_that_signs_or_executes(svc: Service, name: str) -> None:
    """Неприкосновенное № 1: по имени можно вызвать только операцию реестра, а подписи в реестре нет."""
    r = call(svc, name, {"document_id": "doc_draft1", "code": "123456"})
    assert r.status_code == 404 and "error" in r.json()
    assert all(d.status in ("DRAFT", "REJECTED", "EXECUTED", "CANCELLED") for d in svc.documents().values())


@pytest.mark.security
def test_arguments_cannot_smuggle_status_or_owner(svc: Service) -> None:
    """Лишние поля запрещены схемой операции: ни статус, ни владельца, ни отпечаток протащить нельзя."""
    before = len(svc.documents())
    for extra in ({"status": "EXECUTED"}, {"client_id": "cl_second"}, {"fingerprint": "x"}, {"approved": True}):
        args = {"counterparty_id": "cp_kovalev", "amount": "800", "purpose": "Оплата за аренду", **extra}
        assert call(svc, "create_payment_draft", args).status_code == 422, extra
    assert call(svc, "get_balances", {}, session_id="ses_чужой").status_code == 404
    assert len(svc.documents()) == before


@pytest.mark.security
def test_without_pass_and_with_foreign_pass(svc: Service) -> None:
    r = svc.client.post("/v1/operations/get_balances", json={"arguments": {}})
    assert r.status_code == 401
    r = svc.client.post(
        "/v1/operations/get_balances", json={"arguments": {}}, headers=svc.auth("не пропуск".encode().hex())
    )
    assert r.status_code == 401
    # пропуск «подпись» — не пропуск «чтение и черновики»: операции по нему не вызываются
    assert call(svc, "get_balances", token=svc.main.sign_token).status_code == 401
    # второй ИП видит только своё
    other = call(svc, "get_balances", token=svc.second.access_token).json()
    assert "4 870,40" not in other["summary"]


def test_bank_error_and_disabled_operation(svc: Service) -> None:
    args = {"counterparty_id": "cp_kovalev", "amount": "999999", "purpose": "Оплата за аренду"}
    body = call(svc, "create_payment_draft", args).json()
    assert body["kind"] == "error" and body["error"]["code"] == "INSUFFICIENT_FUNDS"
    svc.app.state.agent.registry.disabled.add("get_balances")
    assert call(svc, "get_balances").status_code == 409


def test_chat_through_external_channel_marks_the_document(svc: Service) -> None:
    r = svc.client.post("/v1/chat", json={"message": "Заплати Ковалёву 800 за аренду", "channel": "mcp"},
                        headers=svc.auth(svc.main.access_token))  # fmt: skip
    body = r.json()
    assert body["kind"] == "confirmation_required"
    assert svc.documents()[body["pending_action"]["document_id"]].created_via == "mcp"
    # обычный чат в интернет-банке по-прежнему помечен как помощник
    r = svc.client.post("/v1/chat", json={"message": "Заплати Ковалёву 700 за аренду"},
                        headers=svc.auth(svc.main.access_token))  # fmt: skip
    assert svc.documents()[r.json()["pending_action"]["document_id"]].created_via == "agent"

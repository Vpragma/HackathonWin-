"""Паспорт платежа, «Почему так?» и выгрузка журнала: сервис помощника внутри процесса, банк в памяти, заглушка.

Приёмка t2-6: паспорт подписанного платежа содержит реплику, шаги, проверки, подтверждение кодом и путь
до «исполнен»; по одному trace_id восстанавливается путь от реплики до «исполнен» (пункт 2.15); второй ИП
получает 404 на чужой паспорт и след; в паспорте и выгрузке нет открытых имён, УНП, счетов, пропусков и кода.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest

from apps.agent.explain.views import install
from apps.agent.gateway.demo_data import MAIN
from apps.agent.gateway.memory import MemoryGateway
from apps.agent.tests.conftest import Service, make_service
from apps.common.bank import PaymentDraftInput

PAY = "Заплати Ковалёву 800 за аренду"


@pytest.fixture
def svc(tmp_path) -> Iterator[Service]:
    s = make_service(tmp_path)
    install(s.app)
    with s.client:
        yield s


def pay_and_sign(s: Service) -> tuple[dict, str, str]:
    """Платёж Ковалёву через чат, подпись кодом из «телефона», обработка банком до «исполнен»."""
    answer = s.chat(PAY)
    assert answer["kind"] == "confirmation_required", answer
    doc_id, fp = answer["pending_action"]["document_id"], answer["pending_action"]["fingerprint"]
    sign = s.auth(s.main.sign_token)
    ch = s.client.post(f"/v1/confirm/{doc_id}/code", json={"fingerprint": fp}, headers=sign)
    assert ch.status_code == 200, ch.text
    code = s.last_code(doc_id)
    body = {"fingerprint": fp, "challenge_id": ch.json()["challenge_id"], "code": code}
    signed = s.client.post(f"/v1/confirm/{doc_id}/sign", json=body, headers=sign)
    assert signed.status_code == 200, signed.text
    for _ in range(3):
        s.clock.advance(minutes=1)
        s.bank.process_all()
        status = s.client.get(f"/v1/confirm/{doc_id}/status", headers=sign).json()["status"]
    assert status == "EXECUTED"
    return answer, doc_id, code


def secrets_of(s: Service, code: str) -> list[str]:
    """Что не должно появиться в паспорте и выгрузке: имена, УНП, счета, пропуска, код подписи."""
    client = s.bank.clients[MAIN]
    profile = client.profile
    values = [profile.name, profile.short_name, profile.unp, "Ковалёв", "Савицкая"]
    values += [a.iban for a in client.accounts.values()]
    kovalev = client.counterparties["cp_kovalev"]
    values += [kovalev.name, kovalev.unp, kovalev.iban]
    values += [s.main.access_token, s.main.sign_token, s.main.phone_token, code]
    return [v for v in values if v]


def leaked(text: str, secrets: list[str]) -> list[str]:
    return [v for v in secrets if v in text]


def test_passport_of_signed_payment(svc):
    answer, doc_id, code = pay_and_sign(svc)
    resp = svc.client.get(f"/v1/documents/{doc_id}/passport", headers=svc.auth(svc.main.access_token))
    assert resp.status_code == 200, resp.text
    p = resp.json()
    assert p["document_id"] == doc_id and p["trace_id"] == answer["trace_id"]
    assert "[КОНТРАГЕНТ_1]" in p["user_message"] and "800" in p["user_message"]
    assert p["requested_by"]["channel"] == "web"
    assert "Платёж контрагенту" in p["understood_as"]
    main = [s["operation"] for s in p["steps"] if "." not in s["id"]]
    assert main == ["find_counterparty", "create_payment_draft"]
    assert any(s["id"].startswith("s2.") for s in p["steps"]), "подшаги черновика: реквизиты, остаток, лимиты"
    assert {c["code"] for c in p["checks"]} >= {"balance_with_fee", "new_payee"}
    assert p["facts"], "факты черновика из памяти сервиса"
    assert p["confirmation"]["method"] == "code"
    assert p["status"] == "EXECUTED"
    assert [h["status"] for h in p["status_history"]][-3:] == ["SIGNED", "ACCEPTED", "EXECUTED"]
    assert p["created_via"] == "agent"
    assert p["fingerprint"] == answer["pending_action"]["fingerprint"]


@pytest.mark.security
def test_passport_has_no_personal_data_tokens_or_code(svc):
    _, doc_id, code = pay_and_sign(svc)
    text = svc.client.get(f"/v1/documents/{doc_id}/passport", headers=svc.auth(svc.main.access_token)).text
    assert leaked(text, secrets_of(svc, code)) == []


def test_trace_restores_path_from_message_to_executed(svc):
    """Пункт 2.15: по одному trace_id — реплика → план → вызовы → черновик → код → подпись → «исполнен»."""
    answer, _, _ = pay_and_sign(svc)
    events = svc.client.get(f"/v1/traces/{answer['trace_id']}", headers=svc.auth(svc.main.access_token)).json()
    kinds = [e["event"] for e in events]
    for needed in ("user_message", "plan", "tool_call", "policy_check", "answer", "signature_requested",
                   "signature_result", "document_status"):  # fmt: skip
        assert needed in kinds, needed
    assert kinds.index("user_message") < kinds.index("signature_result") < kinds.index("document_status")
    assert any("EXECUTED" in (e.get("result_brief") or "") for e in events if e["event"] == "document_status")


def test_why_levels(svc):
    answer, _, code = pay_and_sign(svc)
    auth = svc.auth(svc.main.access_token)
    url = f"/v1/traces/{answer['trace_id']}"
    one = svc.client.get(url, params={"level": 1}, headers=auth).json()
    assert one["kind"] == "short" and set(one) == {"trace_id", "level", "kind", "line"}
    assert "[КОНТРАГЕНТ_1]" in one["line"] and "шагов: 2" in one["line"]
    two = svc.client.get(url, params={"level": 2}, headers=auth).json()
    assert {s["operation"] for s in two["steps"]} == {"find_counterparty", "create_payment_draft"}
    assert two["checks"] and two["plan"]
    assert [x["event"] for x in two["signature"]][:2] == ["signature_requested", "signature_result"]
    assert len([x for x in two["signature"] if x["event"] == "document_status"]) == 1  # повторы опроса схлопнуты
    assert "events" not in two
    three = svc.client.get(url, params={"level": 3}, headers=auth).json()
    assert any(e["event"] == "bank_response" for e in three["events"])
    assert svc.client.get(url, params={"level": 4}, headers=auth).status_code == 422
    for view in (one, two, three):
        assert leaked(json.dumps(view, ensure_ascii=False), secrets_of(svc, code)) == []


@pytest.mark.security
def test_export_is_jsonl_without_personal_data(svc):
    answer, _, code = pay_and_sign(svc)
    resp = svc.client.get(f"/v1/traces/{answer['trace_id']}/export", headers=svc.auth(svc.main.access_token))
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/x-ndjson")
    assert f'filename="trace-{answer["trace_id"]}.jsonl"' in resp.headers["content-disposition"]
    lines = [json.loads(line) for line in resp.text.splitlines()]
    assert lines and all(e["trace_id"] == answer["trace_id"] for e in lines)
    assert leaked(resp.text, secrets_of(svc, code)) == []


@pytest.mark.security
def test_second_client_gets_404_everywhere(svc):
    answer, doc_id, _ = pay_and_sign(svc)
    other = svc.auth(svc.second.access_token)
    trace_id = answer["trace_id"]
    for url in (f"/v1/documents/{doc_id}/passport", f"/v1/traces/{trace_id}", f"/v1/traces/{trace_id}?level=2",
                f"/v1/traces/{trace_id}/export"):  # fmt: skip
        resp = svc.client.get(url, headers=other)
        assert resp.status_code == 404, url
        assert "Ковалёв" not in resp.text and "[КОНТРАГЕНТ" not in resp.text
    assert svc.client.get(f"/v1/traces/{trace_id}").status_code == 401  # без пропуска — не пускаем вовсе


@pytest.mark.security
def test_unknown_and_strange_ids_are_404(svc):
    auth = svc.auth(svc.main.access_token)
    for url in ("/v1/documents/doc_nope/passport", "/v1/traces/tr_nope", "/v1/traces/system",
                "/v1/traces/..%2F..%2Fetc/export"):  # fmt: skip
        assert svc.client.get(url, headers=auth).status_code == 404, url


def test_passport_of_document_created_in_interface(svc):
    """Документ, созданный не помощником, — паспорт с пометкой «создан в интерфейсе», без реплики и шагов."""
    gateway = MemoryGateway(svc.bank, svc.main.access_token, trace_id=None)
    draft = PaymentDraftInput(from_account_id="acc_byn", counterparty_id="cp_kovalev", amount="10.00",
                              purpose="Оплата за аренду")  # fmt: skip
    doc = asyncio.run(gateway.create_payment_draft(draft, idempotency_key="ui-1"))
    svc.documents()[doc.id].created_via = "web"
    resp = svc.client.get(f"/v1/documents/{doc.id}/passport", headers=svc.auth(svc.main.access_token))
    assert resp.status_code == 200, resp.text
    p = resp.json()
    assert p["created_via"] == "web" and p["trace_id"] is None
    assert p["user_message"] is None and p["steps"] == [] and p["understood_as"] == ""
    assert p["confirmation"] is None and p["status"] == "DRAFT"

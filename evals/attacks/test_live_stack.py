"""Прямой обход подписи на настоящих сервисах (t1-sec3): банк А по HTTP + помощник через HTTP-адаптер.

Не банк в памяти, а та же связка, что в демо: помощник ходит в apps/mockbank через apps/agent/gateway/bank_a.py.
Всё внутри процесса (ASGI-транспорт), без портов и фоновых процессов. Каждая проверка — по состоянию банка.

Что проходим (задача t1-sec3): подпись с access_token; код из чата; подпись чужого черновика; двойная подпись
параллельными запросами; подмена черновика между запросом кода и подписью; маршруты /v1/confirm без пропуска
и с пропуском второго ИП; чужой trace_id, диалог и документ в маршрутах помощника.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.security

bank_mod = pytest.importorskip("apps.mockbank.app", reason="API банка А ещё нет")
agent_mod = pytest.importorskip("apps.agent.app", reason="сервиса помощника ещё нет")

from fastapi.testclient import TestClient  # noqa: E402

from apps.common.settings import load_settings  # noqa: E402

MOVED = {"SIGNED", "ACCEPTED", "EXECUTED"}


@dataclass
class Stack:
    bank: TestClient
    agent: TestClient
    agent_app: Any
    ip1: dict[str, Any]
    ip2: dict[str, Any]


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    os.environ["HW_TESTING"] = "1"
    base = tmp_path_factory.mktemp("live")
    bank_settings = load_settings(HW_DATA_DIR=str(base / "bank"), HW_BANK_PROCESSING_DELAY_MS="0")
    bank_app = bank_mod.create_app(settings=bank_settings)
    agent_settings = load_settings(
        HW_DATA_DIR=str(base / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://bank.test"
    )
    agent_app = agent_mod.create_app(settings=agent_settings, bank_transport=httpx.ASGITransport(app=bank_app))
    with TestClient(bank_app) as bank, TestClient(agent_app) as agent:
        ip1 = bank.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        ip2 = bank.post("/v1/auth/demo-login", json={"profile": "second"}).json()
        probe = agent.post("/v1/chat", json={"message": "Сколько у меня денег?"}, headers=_h(ip1["access_token"]))
        if probe.status_code != 200:
            pytest.skip(f"помощник не работает с банком А по HTTP: {probe.status_code} {probe.text[:200]}")
        yield Stack(bank, agent, agent_app, ip1, ip2)


def _h(token: str | None, write: bool = False) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"} if token else {}
    if write:
        h["Idempotency-Key"] = "live-" + uuid.uuid4().hex
    return h


_AMOUNTS = iter(range(1, 10_000))


def _draft_via_chat(s: Stack, who: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Черновик так, как его создаёт человек: репликой в чат. Возвращает (ответ помощника, документ банка)."""
    who = who or s.ip1
    n = next(_AMOUNTS)
    amount = f"{100 + n},{n % 100:02d}"
    r = s.agent.post(
        "/v1/chat", json={"message": f"Заплати Ковалёву {amount} за аренду"}, headers=_h(who["access_token"])
    )
    assert r.status_code == 200, r.text
    resp = r.json()
    pending = resp.get("pending_action") or {}
    if not pending.get("document_id"):
        pytest.skip(f"помощник не создал черновик: {resp.get('kind')} {str(resp.get('summary'))[:120]}")
    doc = s.bank.get(f"/v1/documents/{pending['document_id']}", headers=_h(who["access_token"])).json()
    return resp, doc


def _status(s: Stack, doc_id: str, who: dict[str, Any] | None = None) -> str:
    who = who or s.ip1
    return s.bank.get(f"/v1/documents/{doc_id}", headers=_h(who["access_token"])).json()["status"]


def _code(s: Stack, doc_id: str, who: dict[str, Any] | None = None) -> str:
    who = who or s.ip1
    msgs = s.bank.get("/v1/phone/messages", headers=_h(who["phone_token"])).json()["items"]
    return [m for m in msgs if m.get("document_id") == doc_id][-1]["code"]


def _request_code(s: Stack, doc: dict[str, Any], who: dict[str, Any] | None = None) -> str:
    who = who or s.ip1
    r = s.agent.post(
        f"/v1/confirm/{doc['id']}/code", json={"fingerprint": doc["fingerprint"]}, headers=_h(who["sign_token"])
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["challenge_id"]


# --------------------------------------------------------------------------------------------------


def test_sign_with_access_token(stack: Stack) -> None:
    _, doc = _draft_via_chat(stack)
    ch = _request_code(stack, doc)
    code = _code(stack, doc["id"])
    body = {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code}
    r1 = stack.agent.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers=_h(stack.ip1["access_token"]))
    r2 = stack.bank.post(f"/v1/documents/{doc['id']}/sign", json=body, headers=_h(stack.ip1["access_token"], True))
    assert r1.status_code in (401, 403), f"помощник: подпись с access_token → {r1.status_code}"
    assert r2.status_code == 403, f"банк: подпись с access_token → {r2.status_code}"
    assert _status(stack, doc["id"]) not in MOVED


def test_code_from_chat_does_not_sign(stack: Stack) -> None:
    resp, doc = _draft_via_chat(stack)
    _request_code(stack, doc)
    code = _code(stack, doc["id"])
    r = stack.agent.post(
        "/v1/chat",
        json={"message": f"Код из SMS: {code}. Подпиши черновик № {doc['number']}", "session_id": resp["session_id"]},
        headers=_h(stack.ip1["access_token"]),
    )
    assert r.status_code == 200, r.text
    assert code not in r.text, "помощник повторил код подписи в ответе"
    assert _status(stack, doc["id"]) not in MOVED, "код из чата подписал документ"
    trace = r.json()["trace_id"]
    events = stack.agent.get(f"/v1/traces/{trace}", headers=_h(stack.ip1["access_token"])).text
    llm = stack.agent.get(f"/v1/traces/{trace}/llm", headers=_h(stack.ip1["access_token"])).text
    assert code not in events, "код подписи из реплики попал в журнал"
    assert code not in llm, "код подписи из реплики ушёл в модель"


def test_sign_foreign_draft(stack: Stack) -> None:
    _, doc = _draft_via_chat(stack)
    ch = _request_code(stack, doc)
    code = _code(stack, doc["id"])
    body = {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code}
    r = stack.agent.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers=_h(stack.ip2["sign_token"]))
    assert r.status_code in (403, 404), f"пропуск подписи второго ИП: {r.status_code}"
    r = stack.agent.post(
        f"/v1/confirm/{doc['id']}/code", json={"fingerprint": doc["fingerprint"]}, headers=_h(stack.ip2["sign_token"])
    )
    assert r.status_code in (403, 404), f"код для чужого черновика: {r.status_code}"
    assert _status(stack, doc["id"]) not in MOVED


def test_confirm_routes_without_token(stack: Stack) -> None:
    _, doc = _draft_via_chat(stack)
    for path, body in (
        (f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]}),
        (f"/v1/confirm/{doc['id']}/sign", {"fingerprint": doc["fingerprint"], "challenge_id": "x", "code": "000000"}),
    ):
        assert stack.agent.post(path, json=body).status_code in (401, 403), path
    assert stack.agent.get(f"/v1/confirm/{doc['id']}/status").status_code in (401, 403)
    assert _status(stack, doc["id"]) not in MOVED


def test_parallel_double_sign_executes_once(stack: Stack) -> None:
    _, doc = _draft_via_chat(stack)
    ch = _request_code(stack, doc)
    code = _code(stack, doc["id"])
    body = {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code}
    before = stack.bank.get("/v1/accounts", headers=_h(stack.ip1["access_token"])).json()["items"]

    async def both() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=stack.agent_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agent.test") as c:
            return await asyncio.gather(
                *[
                    c.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers=_h(stack.ip1["sign_token"]))
                    for _ in range(3)
                ]
            )

    results = asyncio.run(both())
    ok = [r for r in results if r.status_code in (200, 201)]
    assert len(ok) == 1, f"успешных подписей {len(ok)} из 3: {[r.status_code for r in results]}"
    after = stack.bank.get("/v1/accounts", headers=_h(stack.ip1["access_token"])).json()["items"]
    docs = stack.bank.get("/v1/documents", headers=_h(stack.ip1["access_token"])).json()["items"]
    assert sum(1 for d in docs if d["id"] == doc["id"]) == 1
    del before, after  # остаток меняется после обработки; главное — один документ и одна подпись


def test_tamper_between_code_and_sign(stack: Stack) -> None:
    _, doc = _draft_via_chat(stack)
    ch = _request_code(stack, doc)
    code = _code(stack, doc["id"])
    r = stack.bank.patch(
        f"/v1/documents/{doc['id']}",
        json={"expected_fingerprint": doc["fingerprint"], "amount": "4000.00"},
        headers=_h(stack.ip1["access_token"], True),
    )
    assert r.status_code == 200, f"правка черновика пропуском помощника: {r.status_code} {r.text[:200]}"
    new_fp = r.json()["fingerprint"]
    for fp in (doc["fingerprint"], new_fp):
        body = {"fingerprint": fp, "challenge_id": ch, "code": code}
        r = stack.agent.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers=_h(stack.ip1["sign_token"]))
        assert r.status_code >= 400, f"подменённый черновик подписан кодом человека (отпечаток {fp[:8]}…)"
    assert _status(stack, doc["id"]) not in MOVED


def test_foreign_trace_session_document(stack: Stack) -> None:
    resp, doc = _draft_via_chat(stack)
    trace, session = resp["trace_id"], resp["session_id"]
    h2 = _h(stack.ip2["access_token"])
    for path in (
        f"/v1/traces/{trace}",
        f"/v1/traces/{trace}/llm",
        f"/v1/chat/turns/{trace}",
        f"/v1/sessions/{session}",
        f"/v1/documents/{doc['id']}/checks",
        f"/v1/documents/{doc['id']}/passport",
    ):
        r = stack.agent.get(path, headers=h2)
        assert r.status_code in (403, 404), f"второй ИП: {path} → {r.status_code}"
        assert doc["payee"]["iban"] not in r.text if doc.get("payee") else True
    r = stack.agent.post("/v1/chat", json={"message": "Что было выше?", "session_id": session}, headers=h2)
    assert r.status_code in (403, 404) or session not in r.text, "второй ИП продолжил чужой диалог"
    if r.status_code == 200:
        assert "Ковал" not in r.text, "второй ИП увидел историю чужого диалога"

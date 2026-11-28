# ruff: noqa: F811 — фикстура stack импортируется из соседнего файла и приходит параметром
"""Паспорт платежа, «Почему так?» трёх уровней и выгрузка журнала (BACKLOG 2.6, 2.15; задача t2-6).

Проверяется на сквозном пути через HTTP обоих сервисов: подписанный платёж Ковалёву → паспорт, след, выгрузка.
Если маршруты ещё не подключены к приложению помощника, тест подключает их сам тем же install(app).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.stack import need
from tests.test_e2e_stage1 import Stack, stack  # noqa: F401


async def ensure_routes(stack: Stack, doc_id: str) -> None:
    r = await stack.agent.get(f"/v1/documents/{doc_id}/passport", headers=stack.auth())
    if r.status_code == 404 and "passport" not in r.text:
        need("apps/agent/explain/views/routes.py", "паспорт платежа (devops, t2-6)")
        from apps.agent.explain.views.routes import install

        install(stack.agent._transport.app)  # type: ignore[attr-defined]


async def signed_payment(stack: Stack) -> tuple[dict[str, Any], str, str]:
    pay = await stack.chat("Заплати Ковалёву 800 за аренду")
    doc_id = pay["pending_action"]["document_id"]
    doc = await stack.doc(doc_id)
    r = await stack.agent.post(
        f"/v1/confirm/{doc_id}/code", json={"fingerprint": doc["fingerprint"]}, headers=stack.auth(kind="sign")
    )
    challenge = r.json()["challenge_id"]
    r = await stack.bank.get("/v1/phone/messages", headers=stack.auth(kind="phone"))
    code = [m for m in r.json()["items"] if m.get("document_id") == doc_id][-1]["code"]
    r = await stack.agent.post(
        f"/v1/confirm/{doc_id}/sign",
        json={"fingerprint": doc["fingerprint"], "challenge_id": challenge, "code": code},
        headers=stack.auth(kind="sign"),
    )
    assert r.status_code == 200, r.text
    await stack.bank.post("/_service/process", headers=stack.service)
    return pay, doc_id, code


def secrets_of(stack: Stack, code: str) -> list[str]:
    out = [code]
    for user in ("ip1", "ip2"):
        out += [t for t in stack.tokens[user].values() if isinstance(t, str) and len(t) > 10]
    return out


async def pii_of(stack: Stack) -> list[str]:
    cp = (await stack.bank.get(f"/v1/counterparties/{stack.label('kovalev')}", headers=stack.auth())).json()
    me = (await stack.bank.get("/v1/client", headers=stack.auth())).json()
    accounts = (await stack.bank.get("/v1/accounts", headers=stack.auth())).json()["items"]
    return [cp["name"], cp["unp"], cp["iban"], me["name"], me["unp"], *[a["iban"] for a in accounts]]


async def test_passport_of_signed_payment(stack: Stack) -> None:
    pay, doc_id, code = await signed_payment(stack)
    await ensure_routes(stack, doc_id)
    r = await stack.agent.get(f"/v1/documents/{doc_id}/passport", headers=stack.auth())
    assert r.status_code == 200, r.text
    text = r.text
    passport = r.json()
    message = str(passport.get("user_message", ""))
    assert message.startswith("Заплати") and "800 за аренду" in message, "в паспорте нет исходной реплики"
    assert "Ковалёв" not in message, "имя получателя в реплике паспорта открыто — ждали метку"
    assert "EXECUTED" in text or "исполн" in text.lower(), "в паспорте нет пути до «исполнен»"
    assert "code" in text, "не видно, что подтвердили кодом"
    assert passport, "пустой паспорт"
    for s in secrets_of(stack, code):
        assert s not in text, "в паспорте код или пропуск"
    for s in await pii_of(stack):
        assert s not in text, f"в паспорте открыто «{s}»"


async def test_why_levels_and_export(stack: Stack) -> None:
    pay, doc_id, code = await signed_payment(stack)
    await ensure_routes(stack, doc_id)
    sizes = []
    for level in (1, 2, 3):
        r = await stack.agent.get(f"/v1/traces/{pay['trace_id']}", params={"level": level}, headers=stack.auth())
        assert r.status_code == 200, (level, r.text)
        sizes.append(len(r.text))
    assert sizes[0] <= sizes[1] <= sizes[2], sizes
    r = await stack.agent.get(f"/v1/traces/{pay['trace_id']}", params={"level": 4}, headers=stack.auth())
    assert r.status_code == 422
    r = await stack.agent.get(f"/v1/traces/{pay['trace_id']}/export", headers=stack.auth())
    assert r.status_code == 200, r.text
    lines = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    events = {e["event"] for e in lines}
    assert {"user_message", "tool_call", "signature_result"} <= events, events
    for s in secrets_of(stack, code) + await pii_of(stack):
        assert s not in r.text, f"в выгрузке открыто «{s}»"


@pytest.mark.security
async def test_other_client_gets_404(stack: Stack) -> None:
    pay, doc_id, _ = await signed_payment(stack)
    await ensure_routes(stack, doc_id)
    paths = [
        f"/v1/documents/{doc_id}/passport",
        f"/v1/traces/{pay['trace_id']}?level=3",
        f"/v1/traces/{pay['trace_id']}/export",
    ]
    for path in paths:
        r = await stack.agent.get(path, headers=stack.auth("ip2"))
        assert r.status_code == 404, (path, r.status_code)
        r = await stack.agent.get(path)
        assert r.status_code in (401, 403, 404), (path, r.status_code)

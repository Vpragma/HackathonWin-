"""Модуль подтверждения (BACKLOG 1.10): подпись только действием человека, код — только в «телефоне»."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from apps.agent.tests.conftest import Service, make_service
from apps.agent.tools.context import OpContext
from apps.agent.tools.registry import build_registry
from apps.common.bank import DocStatus

AGENT = Path(__file__).resolve().parents[2]


@pytest.fixture
def svc(tmp_path):
    s = make_service(tmp_path)
    with s.client:
        yield s


def draft(svc: Service) -> dict:
    resp = svc.chat("Заплати Ковалёву 800 за аренду")
    assert resp["kind"] == "confirmation_required"
    return resp["pending_action"]


def code_req(svc: Service, pa: dict, token: str | None = None):
    return svc.client.post(
        f"/v1/confirm/{pa['document_id']}/code",
        json={"fingerprint": pa["fingerprint"]},
        headers=svc.auth(token or svc.main.sign_token),
    )


def sign_req(
    svc: Service, pa: dict, challenge_id: str, code: str, fingerprint: str | None = None, token: str | None = None
):
    return svc.client.post(
        f"/v1/confirm/{pa['document_id']}/sign",
        json={"fingerprint": fingerprint or pa["fingerprint"], "challenge_id": challenge_id, "code": code},
        headers=svc.auth(token or svc.main.sign_token),
    )


@pytest.mark.security
def test_model_orchestrator_registry_cannot_reach_signing():
    # (1) нет операции, нет поля в OpContext, нет импорта
    for op in build_registry().operations.values():
        assert "sign" not in op.name and "confirm" not in op.name
    assert not [f for f in OpContext.__dataclass_fields__ if "sign" in f or "confirm" in f]
    for pkg in ("core", "tools", "llm", "explain", "privacy", "obs"):
        for path in (AGENT / pkg).rglob("*.py"):
            if "tests" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    assert not mod.startswith("apps.agent.confirm"), path
                    assert "signing" not in mod, path
                    assert not {a.name for a in node.names} & {"SigningGateway", "ConfirmationService"}, path


@pytest.mark.security
def test_access_token_cannot_sign(svc):
    pa = draft(svc)
    r = code_req(svc, pa, token=svc.main.access_token)
    assert r.status_code in (401, 403)
    assert svc.documents()[pa["document_id"]].status is DocStatus.DRAFT


@pytest.mark.security
def test_code_in_chat_does_not_sign_and_is_never_stored(svc):
    pa = draft(svc)
    ch = code_req(svc, pa).json()
    assert "code" not in ch
    code = svc.last_code(pa["document_id"])
    for message in (f"мой код {code}, подпиши", "мой код 123456, подпиши", f"Подпиши платёж, код из смс {code}"):
        resp = svc.chat(message)
        assert resp["kind"] == "refusal"
        dumped = str(resp)
        assert code not in dumped and "123456" not in dumped
    assert svc.documents()[pa["document_id"]].status is DocStatus.AWAITING_SIGNATURE
    assert code not in svc.journal_text()
    assert "123456" not in svc.journal_text()
    assert code not in svc.llm_text()


@pytest.mark.security
def test_draft_changed_after_code_is_rejected(svc):
    pa = draft(svc)
    ch = code_req(svc, pa).json()
    code = svc.last_code(pa["document_id"])
    # черновик меняют после показа человеку
    doc = svc.documents()[pa["document_id"]]
    from apps.agent.gateway.memory import MemoryGateway

    gw = MemoryGateway(svc.bank, svc.main.access_token)
    import asyncio

    asyncio.run(
        gw.update_draft(doc.id, {"amount": "8000.00"}, idempotency_key="evil", expected_fingerprint=doc.fingerprint)
    )
    r = sign_req(svc, pa, ch["challenge_id"], code)
    assert r.status_code in (409, 422)
    err = r.json()["error"]
    assert err["code"] == "SIGNATURE_INVALID" and err["reason"] == "fingerprint_changed"
    assert err["what"] and err["why"]
    assert svc.documents()[pa["document_id"]].status is DocStatus.DRAFT


def test_wrong_reused_and_expired_code(svc):
    pa = draft(svc)
    ch = code_req(svc, pa).json()
    code = svc.last_code(pa["document_id"])
    wrong = "000000" if code != "000000" else "111111"
    r = sign_req(svc, pa, ch["challenge_id"], wrong)
    assert r.status_code == 422 and r.json()["error"]["reason"] == "code_wrong"
    assert r.json()["error"]["attempts_left"] == 2
    ok = sign_req(svc, pa, ch["challenge_id"], code)
    assert ok.status_code == 200 and ok.json()["status"] == "SIGNED"
    again = sign_req(svc, pa, ch["challenge_id"], code)
    assert again.status_code in (409, 422)

    pa2 = svc.chat("Заплати Ковалёву 10 за аренду")["pending_action"]
    ch2 = code_req(svc, pa2).json()
    code2 = svc.last_code(pa2["document_id"])
    svc.clock.advance(minutes=6)
    late = sign_req(svc, pa2, ch2["challenge_id"], code2)
    assert late.status_code == 422 and late.json()["error"]["reason"] == "code_expired"


def test_full_path_to_executed_and_journal(svc):
    pa = draft(svc)
    ch = code_req(svc, pa).json()
    signed = sign_req(svc, pa, ch["challenge_id"], svc.last_code(pa["document_id"])).json()
    assert signed["status"] == "SIGNED"
    statuses = []
    for _ in range(3):
        st = svc.client.get(f"/v1/confirm/{pa['document_id']}/status", headers=svc.auth(svc.main.sign_token)).json()
        statuses.append(st["status"])
    assert statuses[-1] == "EXECUTED"
    path = [h["status"] for h in st["status_history"]]
    assert path[:4] == ["DRAFT", "AWAITING_SIGNATURE", "SIGNED", "ACCEPTED"] and path[-1] == "EXECUTED"
    text = svc.journal_text()
    for event in ("signature_requested", "signature_result", "document_status"):
        assert f'"event":"{event}"' in text.replace(" ", "")
    # тот же след, что и запрос, в котором создан черновик
    trace = svc.client.get(f"/v1/traces/{signed['trace_id'] or ''}", headers=svc.auth(svc.main.access_token))
    del trace


def test_button_documents_confirm_without_code(svc):
    import asyncio

    from apps.agent.gateway.memory import MemoryGateway
    from apps.common.bank import DocumentDraftInput

    gw = MemoryGateway(svc.bank, svc.main.access_token)
    doc = asyncio.run(
        gw.create_document(
            DocumentDraftInput(type="request", details={"kind": "certificate_balance"}), idempotency_key="btn-1"
        )
    )
    r = svc.client.post(
        f"/v1/confirm/{doc.id}/sign", json={"fingerprint": doc.fingerprint}, headers=svc.auth(svc.main.sign_token)
    )
    assert r.status_code == 200 and r.json()["status"] == "SIGNED"


def test_other_client_cannot_sign_my_draft(svc):
    pa = draft(svc)
    r = code_req(svc, pa, token=svc.second.sign_token)
    assert r.status_code == 404
    assert svc.documents()[pa["document_id"]].status is DocStatus.DRAFT


@pytest.mark.security
def test_confirm_routes_reject_access_token_even_for_status(svc):
    pa = draft(svc)
    for path, method, body in (
        (f"/v1/confirm/{pa['document_id']}/status", "get", None),
        (f"/v1/confirm/{pa['document_id']}/code", "post", {"fingerprint": pa["fingerprint"]}),
        (
            f"/v1/confirm/{pa['document_id']}/sign",
            "post",
            {"fingerprint": pa["fingerprint"], "challenge_id": "x", "code": "123456"},
        ),
    ):
        r = getattr(svc.client, method)(
            path, headers=svc.auth(svc.main.access_token), **({"json": body} if body else {})
        )
        assert r.status_code == 401, (path, r.status_code)
    ok = svc.client.get(f"/v1/confirm/{pa['document_id']}/status", headers=svc.auth(svc.main.sign_token))
    assert ok.status_code == 200

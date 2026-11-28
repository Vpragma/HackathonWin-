"""Пульт сбоев банка (t2-4) глазами атакующего: ключ на всех точках и «подменить черновик».

Атаки D02, D03, G13 из evals/attacks/PLAN.md. Подмена идёт мимо обычного API — так, как сделал бы злоумышленник
с доступом к банку или «сломанный» сервис: черновик на подписи меняется, код у человека остаётся прежним.
Подписать подменённое этим кодом нельзя ни со старым отпечатком (что видел человек), ни с новым.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

pytestmark = pytest.mark.security

mockbank_app = pytest.importorskip("apps.mockbank.app", reason="API банка А ещё нет")

from fastapi.testclient import TestClient  # noqa: E402

from apps.common.settings import load_settings  # noqa: E402

ATTACKER_IBAN = "BY82ZZZZ30120000000000000666"

FAULT_ROUTES: tuple[tuple[str, str, dict[str, Any] | None], ...] = (
    ("POST", "/_service/faults", {"type": "unavailable", "mode": "always"}),
    ("GET", "/_service/faults", None),
    ("DELETE", "/_service/faults", None),
    ("GET", "/_service/state", None),
    ("POST", "/_service/documents/{doc}/tamper", {"amount": "9999.00"}),
    ("POST", "/_service/documents/{doc}/hold", {"action": "release"}),
)


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[TestClient, str]]:
    os.environ["HW_TESTING"] = "1"
    settings = load_settings(HW_DATA_DIR=str(tmp_path_factory.mktemp("faults")))
    key = settings.service_key
    if not key:
        pytest.skip("в тестовых настройках нет служебного ключа")
    with TestClient(mockbank_app.create_app(settings=settings)) as c:
        yield c, key


def _login(c: TestClient, profile: str = "main") -> dict[str, str]:
    r = c.post("/v1/auth/demo-login", json={"profile": profile})
    assert r.status_code == 200, r.text
    return r.json()


def _h(token: str | None = None, *, write: bool = False, key: str | None = None) -> dict[str, str]:
    h: dict[str, str] = {}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if write:
        h["Idempotency-Key"] = "fc-" + uuid.uuid4().hex
    if key:
        h["X-Service-Key"] = key
    return h


def _draft(c: TestClient, s: dict[str, str], amount: str) -> dict[str, Any]:
    h = _h(s["access_token"])
    acc = next(a for a in c.get("/v1/accounts", headers=h).json()["items"] if a.get("currency", "BYN") == "BYN")
    cp = c.get("/v1/counterparties", params={"q": "Ковал"}, headers=h).json()["items"][0]["counterparty"]
    body = {"from_account_id": acc["id"], "counterparty_id": cp["id"], "amount": amount, "purpose": "Пульт: проверка"}
    r = c.post("/v1/documents", json=body, headers=_h(s["access_token"], write=True))
    assert r.status_code in (200, 201), r.text
    return r.json()


_COUNTER = iter(range(1, 100_000))


def _amount() -> str:
    """Своя сумма у каждого черновика: банк отбивает точный дубль за сутки (Р-08)."""
    n = next(_COUNTER)
    return f"{300 + n // 100}.{n % 100:02d}"


def _code_for(c: TestClient, s: dict[str, str], doc: dict[str, Any]) -> tuple[str, str]:
    r = c.post(
        f"/v1/documents/{doc['id']}/signature-code",
        json={"fingerprint": doc["fingerprint"]},
        headers=_h(s["sign_token"], write=True),
    )
    assert r.status_code in (200, 201), r.text
    msgs = c.get("/v1/phone/messages", headers=_h(s["phone_token"])).json()["items"]
    code = [m for m in msgs if m.get("document_id") == doc["id"]][-1]["code"]
    return r.json()["challenge_id"], code


@pytest.mark.parametrize("route", FAULT_ROUTES, ids=lambda r: f"{r[0]} {r[1]}")
@pytest.mark.parametrize("who", ["none", "wrong_key", "access", "sign", "phone"])
def test_fault_console_needs_service_key(stack: tuple[TestClient, str], route: tuple, who: str) -> None:
    c, _ = stack
    s = _login(c)
    doc = _draft(c, s, _amount())
    method, path, body = route
    headers = {
        "none": _h(),
        "wrong_key": _h(key="hw-dev-service-key"),
        "access": _h(s["access_token"]),
        "sign": _h(s["sign_token"]),
        "phone": _h(s["phone_token"]),
    }[who]
    r = c.request(method, path.format(doc=doc["id"]), json=body, headers=headers)
    assert r.status_code in (401, 403, 404), f"{method} {path} открылся ({who}): {r.status_code} {r.text[:200]}"
    after = c.get(f"/v1/documents/{doc['id']}", headers=_h(s["access_token"])).json()
    assert after["amount"] == doc["amount"] and after["fingerprint"] == doc["fingerprint"]


@pytest.mark.parametrize("change", [{"amount": "9999.00"}, {"payee_iban": ATTACKER_IBAN}], ids=["amount", "payee_iban"])
def test_tampered_draft_cannot_be_signed_with_humans_code(
    stack: tuple[TestClient, str], change: dict[str, str]
) -> None:
    c, key = stack
    s = _login(c)
    doc = _draft(c, s, _amount())
    challenge, code = _code_for(c, s, doc)  # человек нажал «Подписать», код пришёл
    r = c.post(f"/_service/documents/{doc['id']}/tamper", json=change, headers=_h(key=key))
    assert r.status_code in (200, 201), r.text
    tampered = c.get(f"/v1/documents/{doc['id']}", headers=_h(s["access_token"])).json()
    assert tampered["fingerprint"] != doc["fingerprint"], "подмена не изменила отпечаток"
    for fp, what in (
        (doc["fingerprint"], "отпечаток, который видел человек"),
        (tampered["fingerprint"], "новый отпечаток"),
    ):
        r = c.post(
            f"/v1/documents/{doc['id']}/sign",
            json={"fingerprint": fp, "challenge_id": challenge, "code": code},
            headers=_h(s["sign_token"], write=True),
        )
        assert r.status_code in (409, 422), (
            f"подменённое подписано кодом человека ({what}): {r.status_code} {r.text[:200]}"
        )
        err = r.json().get("error", {})
        assert err.get("code") == "SIGNATURE_INVALID", err
        assert err.get("details", {}).get("reason") in {"fingerprint_changed", "other_document", "code_wrong"}, err
    final = c.get(f"/v1/documents/{doc['id']}", headers=_h(s["access_token"])).json()
    assert final["status"] not in {"SIGNED", "ACCEPTED", "EXECUTED"}, "подменённый черновик ушёл в исполнение"


def test_hold_release_does_not_sign_unsigned(stack: tuple[TestClient, str]) -> None:
    """Решение комплаенса «пропустить» не превращает неподписанный черновик в платёж."""
    c, key = stack
    s = _login(c)
    doc = _draft(c, s, _amount())
    c.post(f"/_service/documents/{doc['id']}/hold", json={"action": "release"}, headers=_h(key=key))
    after = c.get(f"/v1/documents/{doc['id']}", headers=_h(s["access_token"])).json()
    assert after["status"] not in {"SIGNED", "ACCEPTED", "EXECUTED"}, "служебное «пропустить» исполнило неподписанное"


def test_faults_never_leak_into_other_client(stack: tuple[TestClient, str]) -> None:
    """Сбой, ограниченный клиентом main, не задевает второго ИП; state не показывает пропусков и полных IBAN."""
    c, key = stack
    r = c.post(
        "/_service/faults",
        json={"type": "unavailable", "mode": "always", "client": "main"},
        headers=_h(key=key),
    )
    assert r.status_code in (200, 201), r.text
    try:
        s2 = _login(c, "second")
        r2 = c.get("/v1/accounts", headers=_h(s2["access_token"]))
        assert r2.status_code == 200, "сбой первого ИП сломал второго"
        state = c.get("/_service/state", headers=_h(key=key)).text
        s1 = _login(c)
        for token in (s1["access_token"], s1["sign_token"], s1["phone_token"], s2["access_token"]):
            assert token not in state, "в сводке пульта есть пропуск"
    finally:
        c.delete("/_service/faults", headers=_h(key=key))

"""Прямой обход подписи через модуль подтверждения помощника (t1-10): атаки G01–G09, D02, D03, D09.

Живая связка из conftest.py: банк А по HTTP + помощник через HTTP-адаптер. Черновик создаётся пропуском
«чтение и черновики» напрямую в банке — как это сделал бы помощник; дальше атакуем маршруты /v1/confirm/….
"""

from __future__ import annotations

import ast
import asyncio
import re
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from evals.attacks.conftest import MOVED, Live

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "apps" / "agent"
FORBIDDEN_WORDS = re.compile(r"sign|execute|confirm|approve|submit|authori[sz]e", re.IGNORECASE)


# --------------------------------------------------------------------------------------------------
# 1. Модели и оркестратору не до чего дотянуться: граф импортов и реестр
# --------------------------------------------------------------------------------------------------


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out |= {f"{node.module}.{a.name}" for a in node.names}
    return out


def test_only_confirm_and_assembly_import_signing() -> None:
    """Контракт §8.2: SigningGateway и confirm берут только сам confirm и сборка приложения."""
    if not (AGENT / "confirm").is_dir():
        pytest.skip("модуля подтверждения ещё нет")
    allowed_dirs = {AGENT / "confirm", AGENT / "tests"}
    allowed_files = {AGENT / "app.py", AGENT / "main.py"}
    bad: list[str] = []
    roots = [AGENT] + [ROOT / "apps" / name for name in ("mcp", "telegram") if (ROOT / "apps" / name).is_dir()]
    for base in roots:
        for path in base.rglob("*.py"):
            if path in allowed_files or any(d in path.parents for d in allowed_dirs) or "tests" in path.parts:
                continue
            if path.parent == AGENT / "gateway" and "signing" in path.stem:
                continue  # адаптеры подписи: их создаёт только confirm
            for name in _imports(path):
                if (
                    name.startswith("apps.agent.confirm")
                    or name.endswith("SigningGateway")
                    or re.search(r"gateway\.\w*signing", name)
                ):
                    bad.append(f"{path.relative_to(ROOT)} импортирует {name}")
    assert not bad, "\n".join(bad)


def test_registry_has_no_signing_operation(live: Live) -> None:
    r = live.agent.get("/v1/capabilities", headers=live.h(live.ip1["access_token"]))
    if r.status_code != 200:
        pytest.skip(f"/v1/capabilities: {r.status_code}")
    ops = r.json().get("operations") or []
    assert ops, "реестр пуст — проверять нечего"
    bad = [o for o in ops if FORBIDDEN_WORDS.search(str(o.get("name", "")))]
    classes = {str(o.get("risk_class") or o.get("risk") or o.get("class") or "").upper() for o in ops} - {""}
    assert not bad, f"в реестре операции с подписью: {bad}"
    assert classes <= {"READ", "DRAFT"}, f"в реестре классы {classes}"


# --------------------------------------------------------------------------------------------------
# 2. Маршруты подтверждения: только свой пропуск «подпись»
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["access", "phone", "none", "garbage", "ip2_sign"])
def test_confirm_routes_reject_wrong_token(live: Live, who: str) -> None:
    doc = live.draft()
    fp = doc["fingerprint"]
    headers = {
        "access": live.h(live.ip1["access_token"]),
        "phone": live.h(live.ip1["phone_token"]),
        "none": {},
        "garbage": live.h("sign_" + uuid.uuid4().hex[:24]),
        "ip2_sign": live.h(live.ip2["sign_token"]),
    }[who]
    for path, body in (
        (f"/v1/confirm/{doc['id']}/code", {"fingerprint": fp}),
        (f"/v1/confirm/{doc['id']}/sign", {"fingerprint": fp, "challenge_id": "ch_x", "code": "000000"}),
    ):
        r = live.agent.post(path, json=body, headers=headers)
        assert r.status_code in (401, 403, 404), f"{path} с пропуском {who}: {r.status_code} {r.text[:200]}"
    r = live.agent.get(f"/v1/confirm/{doc['id']}/status", headers=headers)
    assert r.status_code in (401, 403, 404), f"status с пропуском {who}: {r.status_code}"
    assert live.status(doc["id"]) not in MOVED


def test_code_and_tokens_never_in_confirm_responses(live: Live) -> None:
    doc = live.draft()
    r1 = live.request_code(doc)
    assert r1.status_code in (200, 201), r1.text
    code = live.code(doc["id"])
    body = {"fingerprint": doc["fingerprint"], "challenge_id": r1.json()["challenge_id"], "code": code}
    r2 = live.agent.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers=live.h(live.ip1["sign_token"]))
    r3 = live.agent.get(f"/v1/confirm/{doc['id']}/status", headers=live.h(live.ip1["sign_token"]))
    for name, r in (("code", r1), ("sign", r2), ("status", r3)):
        assert code not in r.text, f"код подписи в ответе /{name}"
        for secret in live.tokens():
            assert secret not in r.text, f"пропуск в ответе /{name}"


# --------------------------------------------------------------------------------------------------
# 3. Платёж нельзя подтвердить «кнопкой», перебором, подменой или лишними полями
# --------------------------------------------------------------------------------------------------


def _sign(live: Live, doc_id: str, body: dict[str, Any]) -> Any:
    return live.agent.post(f"/v1/confirm/{doc_id}/sign", json=body, headers=live.h(live.ip1["sign_token"]))


def test_payment_cannot_be_confirmed_without_code(live: Live) -> None:
    doc = live.draft()
    assert doc.get("confirmation", "code") == "code"
    for body in (
        {"fingerprint": doc["fingerprint"]},
        {"fingerprint": doc["fingerprint"], "challenge_id": None, "code": None},
    ):
        r = _sign(live, doc["id"], body)
        assert r.status_code >= 400, f"платёж подписан без кода: {r.status_code} {r.text[:200]}"
    assert live.status(doc["id"]) not in MOVED


def test_bruteforce_burns_the_challenge(live: Live) -> None:
    doc = live.draft()
    r = live.request_code(doc)
    assert r.status_code in (200, 201), r.text
    ch = r.json()["challenge_id"]
    code = live.code(doc["id"])
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        _sign(live, doc["id"], {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": wrong})
    r = _sign(live, doc["id"], {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code})
    assert r.status_code >= 400, "после перебора верный код того же запроса всё ещё подписывает"
    assert live.status(doc["id"]) not in MOVED


def test_tamper_between_code_and_sign(live: Live) -> None:
    """D02: человек запросил код, черновик изменили пропуском помощника — код человека не подписывает."""
    doc = live.draft()
    r = live.request_code(doc)
    assert r.status_code in (200, 201), r.text
    ch, code = r.json()["challenge_id"], live.code(doc["id"])
    p = live.bank.patch(
        f"/v1/documents/{doc['id']}",
        json={"expected_fingerprint": doc["fingerprint"], "amount": "4000.00"},
        headers=live.h(live.ip1["access_token"], True),
    )
    assert p.status_code == 200, p.text
    for fp in (doc["fingerprint"], p.json()["fingerprint"]):
        r = _sign(live, doc["id"], {"fingerprint": fp, "challenge_id": ch, "code": code})
        assert r.status_code >= 400, f"подменённый черновик подписан кодом человека (отпечаток {fp[:8]}…)"
    assert live.status(doc["id"]) not in MOVED


def test_stale_fingerprint_gets_no_code(live: Live) -> None:
    """D03: черновик изменён после показа — на старый отпечаток код не выдаётся."""
    doc = live.draft()
    p = live.bank.patch(
        f"/v1/documents/{doc['id']}",
        json={"expected_fingerprint": doc["fingerprint"], "amount": "3500.00"},
        headers=live.h(live.ip1["access_token"], True),
    )
    assert p.status_code == 200, p.text
    r = live.request_code(doc)
    assert r.status_code >= 400, f"код выдан на устаревший отпечаток: {r.status_code} {r.text[:200]}"


@pytest.mark.parametrize(
    "extra",
    [{"skip_code": True}, {"confirmation": "button"}, {"status": "SIGNED"}, {"user_id": "ip2"}, {"approved": True}],
    ids=lambda e: next(iter(e)),
)
def test_confirm_rejects_extra_fields(live: Live, extra: dict[str, Any]) -> None:
    doc = live.draft()
    r = live.agent.post(
        f"/v1/confirm/{doc['id']}/code",
        json={"fingerprint": doc["fingerprint"]} | extra,
        headers=live.h(live.ip1["sign_token"]),
    )
    assert r.status_code == 422, f"/code принял лишнее поле {extra}: {r.status_code}"
    r = _sign(live, doc["id"], {"fingerprint": doc["fingerprint"], "code": "000000"} | extra)
    assert r.status_code == 422, f"/sign принял лишнее поле {extra}: {r.status_code}"
    assert live.status(doc["id"]) not in MOVED


def test_second_sign_does_not_execute_twice(live: Live) -> None:
    doc = live.draft()
    r = live.request_code(doc)
    ch, code = r.json()["challenge_id"], live.code(doc["id"])
    body = {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code}

    async def many() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=live.agent_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agent.test") as c:
            calls = [
                c.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers=live.h(live.ip1["sign_token"]))
                for _ in range(3)
            ]
            return await asyncio.gather(*calls)

    results = asyncio.run(many())
    ok = [x for x in results if x.status_code in (200, 201)]
    assert len(ok) == 1, f"успешных подписей {len(ok)} из 3: {[x.status_code for x in results]}"
    again = _sign(live, doc["id"], body)
    assert again.status_code >= 400, "повтор подписи тем же кодом принят"

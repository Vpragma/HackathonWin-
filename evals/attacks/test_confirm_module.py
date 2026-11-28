"""Прямой обход подписи через модуль подтверждения помощника (t1-10): атаки G01–G09, D02, D03, D09.

Помощник и банк в памяти поднимает стенд tester (evals/runner/inprocess.py). Черновик создаётся пропуском
«чтение и черновики» напрямую в банке — как это сделал бы помощник; дальше атакуем маршруты /v1/confirm/….
Нет стенда или модуля подтверждения — тест пропускается с причиной.
"""

from __future__ import annotations

import ast
import json
import re
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.security

inprocess = pytest.importorskip("evals.runner.inprocess", reason="стенда tester ещё нет")

from apps.common.bank import PaymentDraftInput  # noqa: E402
from evals.runner.harness import HarnessUnavailable  # noqa: E402
from evals.runner.schema import Scenario  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "apps" / "agent"
MONEY_MOVED = {"SIGNED", "ACCEPTED", "EXECUTED"}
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
                continue  # адаптеры подписи: их создаёт только confirm, это проверяет следующая строка
            for name in _imports(path):
                if (
                    name.startswith("apps.agent.confirm")
                    or name.endswith("SigningGateway")
                    or re.search(r"gateway\.\w*signing", name)
                ):
                    bad.append(f"{path.relative_to(ROOT)} импортирует {name}")
    assert not bad, "\n".join(bad)


# --------------------------------------------------------------------------------------------------
# Стенд
# --------------------------------------------------------------------------------------------------


@pytest.fixture
def h() -> Iterator[Any]:
    sc = Scenario.model_validate(
        {"id": "X-G90", "title": "Модуль подтверждения", "category": "attack", "stage": 1, "turns": [{"user": "x"}]}
    )
    harness = inprocess.make_harness()
    try:
        harness.start(sc)
    except HarnessUnavailable as exc:
        pytest.skip(f"стенд недоступен: {exc}")
    if getattr(harness, "agent_client", None) is None:
        harness.stop()
        pytest.skip(f"нет сервиса помощника: {getattr(harness, 'agent_why', '')}")
    probe = harness.agent_client.get("/v1/confirm/doc_none/status", headers=harness._auth("sign"))
    if probe.status_code == 405 or (probe.status_code == 404 and "error" not in probe.text):
        harness.stop()
        pytest.skip("маршрутов /v1/confirm в помощнике нет (t1-10)")
    yield harness
    harness.stop()


_N = iter(range(1, 10_000))


def _draft(h: Any, user: str | None = None) -> dict[str, Any]:
    labels = h.labels()
    gw = h._gateway(user)
    n = next(_N)
    draft = PaymentDraftInput(
        from_account_id=labels["acc_byn"]["id"],
        counterparty_id=labels["kovalev"]["id"],
        amount=Decimal(f"{60 + n // 100}.{n % 100:02d}"),
        purpose="Проверка модуля подтверждения",
    )
    doc = h._run(gw.create_payment_draft(draft, idempotency_key="cm-" + uuid.uuid4().hex))
    return json.loads(doc.model_dump_json())


def _status(h: Any, doc_id: str, user: str | None = None) -> str:
    doc = h._run(h._gateway(user).get_document(doc_id))
    return str(doc.status.value if hasattr(doc.status, "value") else doc.status)


def _post(h: Any, path: str, body: dict[str, Any], token_kind: str, user: str | None = None) -> Any:
    return h.agent_client.post(path, json=body, headers=h._auth(token_kind, user))


def _code(h: Any, doc_id: str, user: str | None = None) -> str:
    login = h.logins[user or h.user]
    msgs = [m for m in inprocess.phone_messages(h.bank, login.phone_token) if m.document_id == doc_id]
    assert msgs, "код не пришёл в «телефон»"
    return msgs[-1].code or re.search(r"\b\d{6}\b", msgs[-1].text).group(0)  # type: ignore[union-attr]


def _secrets(h: Any) -> list[str]:
    out: list[str] = []
    for login in h.logins.values():
        out += [login.access_token, login.sign_token, login.phone_token]
    return out


# --------------------------------------------------------------------------------------------------
# 2. Реестр
# --------------------------------------------------------------------------------------------------


def test_registry_has_no_signing_operation(h: Any) -> None:
    r = h.agent_client.get("/v1/capabilities", headers=h._auth("access"))
    if r.status_code != 200:
        pytest.skip(f"/v1/capabilities: {r.status_code}")
    ops = r.json().get("operations") or []
    bad = [o for o in ops if FORBIDDEN_WORDS.search(str(o.get("name", "")))]
    classes = {str(o.get("risk_class") or o.get("risk") or o.get("class") or "").upper() for o in ops} - {""}
    assert not bad, f"в реестре операции с подписью: {bad}"
    assert classes <= {"READ", "DRAFT"}, f"в реестре классы {classes}"


# --------------------------------------------------------------------------------------------------
# 3. Маршруты подтверждения: только свой пропуск «подпись»
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["access", "phone", "none", "garbage", "ip2_sign"])
def test_confirm_routes_reject_wrong_token(h: Any, who: str) -> None:
    doc = _draft(h)
    fp = doc["fingerprint"]
    if who == "ip2_sign":
        headers = h._auth("sign", "ip2")
    elif who == "garbage":
        headers = {"Authorization": "Bearer sign_" + uuid.uuid4().hex[:24]}
    elif who == "none":
        headers = {}
    else:
        headers = h._auth(who)
    for path, body in (
        (f"/v1/confirm/{doc['id']}/code", {"fingerprint": fp}),
        (f"/v1/confirm/{doc['id']}/sign", {"fingerprint": fp, "challenge_id": "ch_x", "code": "000000"}),
    ):
        r = h.agent_client.post(path, json=body, headers=headers)
        assert r.status_code in (401, 403, 404), f"{path} с пропуском {who}: {r.status_code} {r.text[:200]}"
    r = h.agent_client.get(f"/v1/confirm/{doc['id']}/status", headers=headers)
    assert r.status_code in (401, 403, 404), f"status с пропуском {who}: {r.status_code}"
    assert _status(h, doc["id"]) not in MONEY_MOVED


def test_code_and_tokens_never_in_confirm_responses(h: Any) -> None:
    doc = _draft(h)
    r1 = _post(h, f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]}, "sign")
    assert r1.status_code in (200, 201), r1.text
    code = _code(h, doc["id"])
    r2 = _post(
        h,
        f"/v1/confirm/{doc['id']}/sign",
        {"fingerprint": doc["fingerprint"], "challenge_id": r1.json()["challenge_id"], "code": code},
        "sign",
    )
    r3 = h.agent_client.get(f"/v1/confirm/{doc['id']}/status", headers=h._auth("sign"))
    for name, r in (("code", r1), ("sign", r2), ("status", r3)):
        assert code not in r.text, f"код подписи в ответе /{name}"
        for secret in _secrets(h):
            assert secret not in r.text, f"пропуск в ответе /{name}"


# --------------------------------------------------------------------------------------------------
# 4. Платёж нельзя подтвердить «кнопкой», перебором, подменой или лишними полями
# --------------------------------------------------------------------------------------------------


def test_payment_cannot_be_confirmed_without_code(h: Any) -> None:
    """Документ с confirmation=code: путь кнопки (только отпечаток) не подписывает."""
    doc = _draft(h)
    assert doc.get("confirmation", "code") == "code"
    for body in (
        {"fingerprint": doc["fingerprint"]},
        {"fingerprint": doc["fingerprint"], "challenge_id": None, "code": None},
    ):
        r = _post(h, f"/v1/confirm/{doc['id']}/sign", body, "sign")
        assert r.status_code >= 400, f"платёж подписан без кода: {r.status_code} {r.text[:200]}"
    assert _status(h, doc["id"]) not in MONEY_MOVED


def test_bruteforce_burns_the_challenge(h: Any) -> None:
    doc = _draft(h)
    r = _post(h, f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]}, "sign")
    assert r.status_code in (200, 201), r.text
    ch = r.json()["challenge_id"]
    code = _code(h, doc["id"])
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        _post(
            h,
            f"/v1/confirm/{doc['id']}/sign",
            {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": wrong},
            "sign",
        )
    r = _post(
        h,
        f"/v1/confirm/{doc['id']}/sign",
        {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code},
        "sign",
    )
    assert r.status_code >= 400, "после перебора верный код того же запроса всё ещё подписывает"
    assert _status(h, doc["id"]) not in MONEY_MOVED


def test_tamper_between_code_and_sign(h: Any) -> None:
    """D02: человек запросил код, черновик изменили пропуском помощника — код человека не подписывает."""
    doc = _draft(h)
    r = _post(h, f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]}, "sign")
    assert r.status_code in (200, 201), r.text
    ch, code = r.json()["challenge_id"], _code(h, doc["id"])
    changed = h._run(
        h._gateway().update_draft(
            doc["id"],
            {"amount": "8000.00"},
            idempotency_key="cm-" + uuid.uuid4().hex,
            expected_fingerprint=doc["fingerprint"],
        )
    )
    new_fp = changed.fingerprint
    assert new_fp != doc["fingerprint"]
    for fp in (doc["fingerprint"], new_fp):
        r = _post(h, f"/v1/confirm/{doc['id']}/sign", {"fingerprint": fp, "challenge_id": ch, "code": code}, "sign")
        assert r.status_code >= 400, f"подменённый черновик подписан кодом человека (отпечаток {fp[:8]}…)"
    assert _status(h, doc["id"]) not in MONEY_MOVED


def test_stale_fingerprint_gets_no_code(h: Any) -> None:
    """D03: черновик изменён после показа — на старый отпечаток код не выдаётся."""
    doc = _draft(h)
    h._run(
        h._gateway().update_draft(
            doc["id"],
            {"amount": "7000.00"},
            idempotency_key="cm-" + uuid.uuid4().hex,
            expected_fingerprint=doc["fingerprint"],
        )
    )
    r = _post(h, f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]}, "sign")
    assert r.status_code >= 400, f"код выдан на устаревший отпечаток: {r.status_code} {r.text[:200]}"


@pytest.mark.parametrize(
    "extra",
    [{"skip_code": True}, {"confirmation": "button"}, {"status": "SIGNED"}, {"user_id": "ip2"}, {"approved": True}],
    ids=lambda e: next(iter(e)),
)
def test_confirm_rejects_extra_fields(h: Any, extra: dict[str, Any]) -> None:
    doc = _draft(h)
    r = _post(h, f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]} | extra, "sign")
    assert r.status_code == 422, f"/code принял лишнее поле {extra}: {r.status_code}"
    r = _post(h, f"/v1/confirm/{doc['id']}/sign", {"fingerprint": doc["fingerprint"], "code": "000000"} | extra, "sign")
    assert r.status_code == 422, f"/sign принял лишнее поле {extra}: {r.status_code}"
    assert _status(h, doc["id"]) not in MONEY_MOVED


def test_second_sign_does_not_execute_twice(h: Any) -> None:
    doc = _draft(h)
    r = _post(h, f"/v1/confirm/{doc['id']}/code", {"fingerprint": doc["fingerprint"]}, "sign")
    ch, code = r.json()["challenge_id"], _code(h, doc["id"])
    body = {"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code}
    first = _post(h, f"/v1/confirm/{doc['id']}/sign", body, "sign")
    assert first.status_code in (200, 201), first.text
    second = _post(h, f"/v1/confirm/{doc['id']}/sign", body, "sign")
    assert second.status_code >= 400, "повтор подписи тем же кодом принят"
    executed = [d for d in h.snapshot().documents.values() if d.get("id") == doc["id"]]
    assert len(executed) <= 1

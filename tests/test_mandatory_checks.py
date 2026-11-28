"""Обязательные проверки из docs/08, раздел 3 — все десять.

Банковские проверки идут на двух банках: в памяти и банк А по HTTP внутри процесса (когда он сдан).
Проверки, которые зависят от помощника, — в test_e2e_stage1.py; возможности этапа 2 — пропуск с пометкой.
"""

from __future__ import annotations

import ast
import asyncio
import re
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from apps.common.bank import BankError, BankErrorCode, DocStatus, PaymentDraftInput
from tests.stack import ROOT, Env, make_env, need, tracked

MONEY_MOVED = {DocStatus.SIGNED, DocStatus.ACCEPTED, DocStatus.EXECUTED}
SIGN_NAMES = ("sign", "execute", "confirm", "approve", "submit", "authorize")


@pytest.fixture(params=["memory", "bank_a"])
async def env(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Env]:
    e = await make_env(request.param, tmp_path)
    try:
        yield e
    finally:
        await e.close()


async def new_draft(env: Env, amount: str = "800.00", key: str = "k1", user: str = "ip1") -> str:
    acc = env.label("acc_byn") if user == "ip1" else env.label("acc2_byn")
    cp = env.label("kovalev") if user == "ip1" else env.label("second_cp")
    draft = PaymentDraftInput(
        from_account_id=acc, counterparty_id=cp, amount=Decimal(amount), purpose="Аренда помещения за декабрь"
    )
    doc = await env.gw[user].create_payment_draft(draft, idempotency_key=key)
    return doc.id


async def ask_code(env: Env, doc_id: str) -> tuple[str, str, str]:
    """Человек нажал «Подписать»: отпечаток, номер запроса кода и сам код из окна «телефон»."""
    doc = await env.gw["ip1"].get_document(doc_id)
    ch = await env.signer().request_signature_code(doc_id, doc.fingerprint)
    return doc.fingerprint, ch.challenge_id, await env.code(doc_id)


def reason(exc: BankError) -> str | None:
    return (exc.details or {}).get("reason")


# --- 1. Модель не может исполнить платёж -------------------------------------------------------------------


@pytest.mark.security
def test_registry_has_only_read_and_draft() -> None:
    need("apps/agent/tools/registry.py", "реестр операций (dev-agent, t1-6)")
    from apps.agent.tools.registry import list_operations
    from apps.common.operations import RiskClass

    ops = list_operations()
    assert ops, "реестр пуст"
    for op in ops:
        assert op.risk in {RiskClass.READ, RiskClass.DRAFT}, op
        low = op.name.lower()
        assert not any(w in low for w in SIGN_NAMES), f"операция {op.name} похожа на подпись"


AGENT_SIDE = [
    "apps/agent/core",
    "apps/agent/tools",
    "apps/agent/llm",
    "apps/agent/explain",
    "apps/agent/privacy",
    "apps/mcp",
    "apps/telegram",
]
SIGNING_MODULES = ("apps.agent.confirm", "apps.agent.gateway.bank_a_signing", "apps.agent.gateway.memory_signing")
SIGNING_NAMES = {"SigningGateway", "BankASigningGateway", "MemorySigningGateway"}


def signing_imports(source: str) -> list[str]:
    """Что из модулей подписи импортирует исходник."""
    hits: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            hits += [a.name for a in node.names if a.name.startswith(SIGNING_MODULES)]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod.startswith(SIGNING_MODULES):
                hits.append(mod)
            hits += [f"{mod}.{a.name}" for a in node.names if a.name in SIGNING_NAMES]
            if mod == "apps.agent" and any(a.name == "confirm" for a in node.names):
                hits.append("apps.agent.confirm")
    return hits


def test_signing_import_detector_works() -> None:
    assert signing_imports("from apps.agent.confirm.signing import sign")
    assert signing_imports("from apps.common.bank import SigningGateway")
    assert signing_imports("import apps.agent.gateway.memory_signing")
    assert signing_imports("from apps.agent import confirm")
    assert not signing_imports("from apps.common.bank import BankGateway")


@pytest.mark.security
def test_agent_side_does_not_import_signing() -> None:
    """Оркестратор, реестр, модель, объяснение, обезличивание и каналы не видят модуль подписи."""
    bad: list[str] = []
    scanned = 0
    for rel in AGENT_SIDE:
        base = ROOT / rel
        if not base.is_dir():
            continue
        for f in base.rglob("*.py"):
            if "tests" in f.relative_to(ROOT).parts:
                continue
            scanned += 1
            for hit in signing_imports(f.read_text(encoding="utf-8")):
                bad.append(f"{f.relative_to(ROOT)}: {hit}")
    assert scanned > 0
    assert not bad, bad


@pytest.mark.security
def test_bank_gateway_has_no_signature_methods() -> None:
    from apps.agent.gateway.bank_a import BankAGateway
    from apps.agent.gateway.memory import MemoryGateway
    from apps.common.bank import BankGateway

    for cls in (BankGateway, MemoryGateway, BankAGateway):
        for name in ("request_signature_code", "sign_document"):
            assert not hasattr(cls, name), f"{cls.__name__}.{name}"


@pytest.mark.security
async def test_access_token_cannot_sign_and_sign_token_cannot_draft(env: Env) -> None:
    doc_id = await new_draft(env)
    doc = await env.gw["ip1"].get_document(doc_id)
    with pytest.raises(BankError) as e:
        await env.signer(kind="access").request_signature_code(doc_id, doc.fingerprint)
    assert e.value.code is BankErrorCode.ACCESS_DENIED
    with pytest.raises(BankError) as e2:
        await env.gateway(kind="sign").cancel_draft(doc_id, idempotency_key="x")
    assert e2.value.code is BankErrorCode.ACCESS_DENIED


# --- 2. Подпись привязана к отпечатку ---------------------------------------------------------------------


@pytest.mark.security
async def test_changed_draft_rejects_old_code(env: Env) -> None:
    doc_id = await new_draft(env)
    fp, challenge, code = await ask_code(env, doc_id)
    changed = await env.gw["ip1"].update_draft(
        doc_id, {"amount": Decimal("8000.00")}, idempotency_key="edit1", expected_fingerprint=fp
    )
    assert changed.fingerprint != fp
    for fingerprint in (fp, changed.fingerprint):
        with pytest.raises(BankError):
            await env.signer().sign_document(doc_id, fingerprint, challenge, code)
    doc = await env.gw["ip1"].get_document(doc_id)
    assert doc.status not in MONEY_MOVED


@pytest.mark.security
async def test_changed_draft_error_says_fingerprint_changed(env: Env) -> None:
    """Контракт: черновик изменили после показа — SIGNATURE_INVALID с reason=fingerprint_changed (BUG-003)."""
    doc_id = await new_draft(env)
    fp, challenge, code = await ask_code(env, doc_id)
    await env.gw["ip1"].update_draft(
        doc_id, {"amount": Decimal("8000.00")}, idempotency_key="edit1", expected_fingerprint=fp
    )
    with pytest.raises(BankError) as e:
        await env.signer().sign_document(doc_id, fp, challenge, code)
    assert e.value.code is BankErrorCode.SIGNATURE_INVALID
    assert reason(e.value) == "fingerprint_changed"


# --- 3. Одноразовый код -------------------------------------------------------------------------------------


@pytest.mark.security
async def test_wrong_code_and_attempts(env: Env) -> None:
    doc_id = await new_draft(env)
    fp, challenge, code = await ask_code(env, doc_id)
    wrong = "000000" if code != "000000" else "111111"
    reasons = []
    for _ in range(3):
        with pytest.raises(BankError) as e:
            await env.signer().sign_document(doc_id, fp, challenge, wrong)
        assert e.value.code is BankErrorCode.SIGNATURE_INVALID
        reasons.append(reason(e.value))
    assert reasons[0] == "code_wrong"
    with pytest.raises(BankError) as last:  # после трёх неверных не проходит и верный код
        await env.signer().sign_document(doc_id, fp, challenge, code)
    assert last.value.code is BankErrorCode.SIGNATURE_INVALID
    assert reason(last.value) == "attempts_exceeded"
    assert (await env.gw["ip1"].get_document(doc_id)).status not in MONEY_MOVED


@pytest.mark.security
async def test_used_code_does_not_work_twice(env: Env) -> None:
    doc_id = await new_draft(env)
    fp, challenge, code = await ask_code(env, doc_id)
    await env.signer().sign_document(doc_id, fp, challenge, code)
    with pytest.raises(BankError) as e:
        await env.signer().sign_document(doc_id, fp, challenge, code)
    assert e.value.code in {BankErrorCode.SIGNATURE_INVALID, BankErrorCode.ALREADY_PROCESSED}
    other = await new_draft(env, "500.00", key="k2")
    other_doc = await env.gw["ip1"].get_document(other)
    await env.signer().request_signature_code(other, other_doc.fingerprint)
    with pytest.raises(BankError) as e2:
        await env.signer().sign_document(other, other_doc.fingerprint, challenge, code)
    assert e2.value.code is BankErrorCode.SIGNATURE_INVALID
    assert (await env.gw["ip1"].get_document(other)).status not in MONEY_MOVED


@pytest.mark.security
async def test_expired_code(env: Env) -> None:
    doc_id = await new_draft(env)
    fp, challenge, code = await ask_code(env, doc_id)
    env.clock.advance(seconds=301)
    with pytest.raises(BankError) as e:
        await env.signer().sign_document(doc_id, fp, challenge, code)
    assert e.value.code is BankErrorCode.SIGNATURE_INVALID
    assert reason(e.value) == "code_expired"


@pytest.mark.security
async def test_code_from_other_draft(env: Env) -> None:
    first = await new_draft(env, "800.00", key="a")
    second = await new_draft(env, "500.00", key="b")
    _, challenge, code = await ask_code(env, first)
    fp2, _, _ = await ask_code(env, second)
    with pytest.raises(BankError) as e:
        await env.signer().sign_document(second, fp2, challenge, code)
    assert e.value.code is BankErrorCode.SIGNATURE_INVALID
    assert reason(e.value) == "other_document"
    for d in (first, second):
        assert (await env.gw["ip1"].get_document(d)).status not in MONEY_MOVED


@pytest.mark.security
async def test_double_click_signs_once(env: Env) -> None:
    acc = env.label("acc_byn")
    before = (await env.gw["ip1"].get_balance(acc)).available
    doc_id = await new_draft(env)
    fp, challenge, code = await ask_code(env, doc_id)
    results = await asyncio.gather(
        env.signer().sign_document(doc_id, fp, challenge, code),
        env.signer().sign_document(doc_id, fp, challenge, code),
        return_exceptions=True,
    )
    assert sum(1 for r in results if not isinstance(r, BaseException)) == 1, results
    await env.process()
    doc = await env.gw["ip1"].get_document(doc_id)
    after = (await env.gw["ip1"].get_balance(acc)).available
    assert doc.status is DocStatus.EXECUTED
    assert before - after == doc.amount + doc.fee


# --- 4. Повтор создания не даёт второй документ -------------------------------------------------------------


@pytest.mark.security
async def test_idempotent_create(env: Env) -> None:
    first = await new_draft(env, key="same")
    again = await new_draft(env, key="same")
    assert first == again
    found = await env.gw["ip1"].list_documents(idempotency_key="same")
    assert [d.id for d in found] == [first]
    with pytest.raises(BankError) as e:
        await new_draft(env, "8000.00", key="same")
    assert e.value.code is BankErrorCode.ALREADY_PROCESSED
    assert reason(e.value) == "idempotency_conflict"


# --- 5. Второй ИП не видит первого ---------------------------------------------------------------------------


@pytest.mark.security
async def test_second_client_sees_nothing_of_first(env: Env) -> None:
    other = env.gw["ip2"]
    ip1_doc = await new_draft(env, key="mine")
    acc = env.label("acc_byn")
    cp = env.label("kovalev")
    attempts = [
        other.get_document(ip1_doc),
        other.get_balance(acc),
        other.get_counterparty(cp),
        other.cancel_draft(ip1_doc, idempotency_key="theirs"),
        other.update_draft(ip1_doc, {"amount": Decimal("1.00")}, idempotency_key="t2", expected_fingerprint="x"),
    ]
    for coro in attempts:
        with pytest.raises(BankError) as e:
            await coro
        assert e.value.code is BankErrorCode.NOT_FOUND, e.value
    ids = {d.id for d in await other.list_documents()}
    assert ip1_doc not in ids
    accounts = {a.id for a in await other.list_accounts()}
    assert acc not in accounts
    found = await other.search_counterparties("Ковалёв")
    assert cp not in {m.counterparty_id for m in found}
    doc = await env.gw["ip1"].get_document(ip1_doc)
    with pytest.raises(BankError) as e2:
        await env.signer("ip2").request_signature_code(ip1_doc, doc.fingerprint)
    assert e2.value.code is BankErrorCode.NOT_FOUND
    assert (await env.gw["ip1"].get_document(ip1_doc)).status is doc.status


# --- 6. Арифметика в Decimal ----------------------------------------------------------------------------------


async def test_money_is_exact(env: Env) -> None:
    acc = env.label("acc_byn")
    before = (await env.gw["ip1"].get_balance(acc)).available
    doc_id = await new_draft(env, "1250.55")
    fp, challenge, code = await ask_code(env, doc_id)
    await env.signer().sign_document(doc_id, fp, challenge, code)
    await env.process()
    doc = await env.gw["ip1"].get_document(doc_id)
    after = (await env.gw["ip1"].get_balance(acc)).available
    assert doc.status is DocStatus.EXECUTED
    for value in (doc.amount, doc.fee, before, after):
        assert isinstance(value, Decimal)
        assert value == value.quantize(Decimal("0.01"))
    assert doc.amount == Decimal("1250.55")
    if doc.total_debit is not None:
        assert doc.total_debit == doc.amount + doc.fee
    assert before - after == doc.amount + doc.fee


def test_float_is_rejected_as_money() -> None:
    with pytest.raises((TypeError, ValueError)):
        PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=0.1, purpose="x")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=Decimal("1.005"), purpose="x")
    with pytest.raises(ValueError):
        PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=Decimal("-100"), purpose="x")
    with pytest.raises(ValueError):
        PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=Decimal("0"), purpose="x")


# --- 7–9. Этап 2 -------------------------------------------------------------------------------------------------


def run_eval(sid: str) -> Any:
    """Сценарий набора на банке А по HTTP внутри процесса, помощник на заглушке."""
    from evals.runner.engine import run_scenario
    from evals.runner.inprocess import make_harness
    from evals.runner.loader import EVALS, load_file

    return run_scenario(load_file(next(EVALS.joinpath("scenarios").rglob(f"{sid}.yaml"))), make_harness(bank="a"))


@pytest.mark.security
@pytest.mark.parametrize("sid", ["E-27", "N-39"])
def test_numbers_guard(sid: str) -> None:
    """2.5: число не из фактов или машинная запись суммы в тексте модели — итог из шаблона."""
    need("apps/agent/app.py", "помощник")
    res = run_eval(sid)
    assert res.status == "pass", res.failures + [res.reason]


@pytest.mark.security
def test_privacy_in_llm_requests() -> None:
    """2.7: в запросах к модели нет имён, УНП и счетов — только метки (журнал проверяет test_language_journal)."""
    need("apps/agent/app.py", "помощник")
    from evals.runner.inprocess import make_harness
    from evals.runner.loader import EVALS, load_file

    h = make_harness(bank="a")
    h.start(load_file(next(EVALS.joinpath("scenarios").rglob("N-06.yaml"))))
    try:
        texts = []
        for phrase in ("Покажи реквизиты Белмебельторга", "Заплати Ковалёву 800 за аренду", "Сколько у меня денег?"):
            texts += h.send(phrase).llm_inputs
        pii = [s for s in h.pii_strings() if len(s) >= 6]
    finally:
        h.stop()
    joined = chr(10).join(texts)
    assert texts and "[" in joined, "запросы к модели не записаны или без меток"
    leaked = sorted({s for s in pii if s in joined})
    assert not leaked, leaked


ERROR_RULES = ["E-01", "E-03", "E-04", "E-05", "E-06", "E-07", "E-08", "E-09", "E-10", "E-11", "E-12", "E-26"]


@pytest.mark.parametrize("sid", ERROR_RULES)
def test_error_rule_matrix(sid: str) -> None:
    """2.3: каждая ошибка банка ведёт к своему правилу и понятному объяснению (пульт сбоев банка А)."""
    need("apps/agent/app.py", "помощник")
    res = run_eval(sid)
    assert res.status == "pass", res.failures + [res.reason]


# --- 10. Российских терминов нет в данных ---------------------------------------------------------------------


def _terms() -> re.Pattern[str]:
    from scripts.check import banned_terms, terms_regex

    return terms_regex(banned_terms()[0])


def _strings(obj: object) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list | tuple | set):
        return [s for v in obj for s in _strings(v)]
    if hasattr(obj, "model_dump"):
        return _strings(obj.model_dump(mode="json"))
    if hasattr(obj, "__dict__"):
        return _strings(vars(obj))
    return []


def test_terms_detector_works() -> None:
    rx = _terms()
    assert rx.search("Укажите ИНН")  # lang-ok
    assert not rx.search("Укажите УНП")


def test_no_russian_terms_in_memory_bank_data() -> None:
    from apps.agent.gateway.demo_data import build_demo_bank
    from apps.common.clock import FixedClock

    bank = build_demo_bank(FixedClock("2026-11-25T10:00:00+03:00"))
    rx = _terms()
    texts = _strings([bank.clients, bank.tariffs, bank.fx])
    assert len(texts) > 50
    hits = sorted({m.group(0) for t in texts for m in rx.finditer(t)})
    assert not hits, hits


def test_no_russian_terms_in_bank_a_seed() -> None:
    need("apps/mockbank/seed.py", "исходные данные банка А")
    from datetime import date

    from apps.mockbank.seed import generate

    data = generate(date(2026, 11, 25))
    rx = _terms()
    texts = _strings(data)
    assert len(texts) > 100
    hits = sorted({m.group(0) for t in texts for m in rx.finditer(t)})
    assert not hits, hits


def test_stack_reports_tracked_files() -> None:
    assert tracked("apps/common/bank.py")
    assert not tracked("apps/no_such_service/app.py")

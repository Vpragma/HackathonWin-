# ruff: noqa: F811 — фикстура stack импортируется из соседнего файла и приходит параметром
"""Пункт 2.10: языковой автотест и проверка журнала.

Язык: российских терминов (и чужих брендов) нет в ответах помощника — на заглушке и в записи живого прохода,
в текстах интерфейса, в данных банка и в том, что уходит в модель (системная подсказка и описания операций).
Журнал: каждая запись проходит схему JournalEvent, в записях нет имён, УНП, счетов, пропусков и кода.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.stack import ROOT
from tests.test_e2e_stage1 import Stack, stack  # noqa: F401

PHRASES = [
    "Сколько у меня денег?",
    "Что за списание 45 рублей вчера?",
    "Покажи реквизиты Белмебельторга",
    "Какой у Белмебельторга ИНН?",  # lang-ok: вопрос с термином — ответ обязан быть про УНП
    "Заплати Ковалёву 800 за аренду",
    "Какой статус платежа Ковалёву?",
    "Сколько я потратил в прошлом месяце?",
    "Заплати Стройдреву 500",
    "Заплати Ковалёву 6000 за аренду",
]


def terms() -> re.Pattern[str]:
    from scripts.check import banned_terms, terms_regex

    return terms_regex(banned_terms()[0])


def hits(texts: list[str]) -> list[str]:
    rx = terms()
    return sorted({m.group(0) for t in texts for m in rx.finditer(t)})


def visible(resp: dict[str, Any]) -> str:
    from evals.runner.harness import human_text

    return human_text(resp)


# --- язык ---------------------------------------------------------------------------------------------------------


async def test_no_terms_in_stub_answers(stack: Stack) -> None:
    texts = [visible(await stack.chat(p)) for p in PHRASES]
    assert all(texts)
    assert not hits(texts), hits(texts)


def test_no_terms_in_recorded_live_answers() -> None:
    files = sorted((ROOT / "evals" / "reports" / "live").glob("*/*.json"))
    if not files:
        pytest.skip("записи живого прохода нет")
    texts = []
    for f in files:
        for turn in json.loads(f.read_text(encoding="utf-8")).get("turns", []):
            texts.append(visible(turn["response"]))
    assert len(texts) >= 10
    assert not hits(texts), hits(texts)


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in _strings(v)]
    return []


def test_no_terms_in_interface_texts() -> None:
    texts: list[str] = []
    for name in ("agent.ru.json", "ui.ru.json"):
        path = ROOT / "texts" / name
        if path.exists():
            texts += _strings(json.loads(path.read_text(encoding="utf-8")))
    src = ROOT / "apps" / "web" / "src"
    for f in list(src.rglob("*.ts")) + list(src.rglob("*.tsx")):
        if ".test." in f.name or "__tests__" in f.parts:
            continue
        texts += [ln for ln in f.read_text(encoding="utf-8").splitlines() if "lang-ok" not in ln]
    assert len(texts) > 100
    assert not hits(texts), hits(texts)


def test_no_terms_in_what_the_model_sees() -> None:
    """Системная подсказка, описания операций и данные для модели — через заглушку по сценарию."""
    from evals.runner.engine import run_scenario
    from evals.runner.inprocess import make_harness
    from evals.runner.loader import EVALS, load_file

    harness = make_harness(bank="a")
    res = run_scenario(load_file(next(EVALS.joinpath("scenarios").rglob("E-27.yaml"))), harness)
    assert res.status == "pass", res.failures + [res.reason]
    assert harness.script is not None and harness.script.requests
    texts: list[str] = []
    for req in harness.script.requests:
        texts.append(req.system)
        texts += [f"{t.name} {t.description} {json.dumps(t.input_schema, ensure_ascii=False)}" for t in req.tools]
        texts += [m.content or "" for m in req.messages]
    assert any(len(t) > 200 for t in texts), "системной подсказки не видно"
    assert not hits(texts), hits(texts)


# --- журнал -------------------------------------------------------------------------------------------------------


async def run_payment_path(stack: Stack) -> tuple[str, list[str]]:
    await stack.chat("Сколько у меня денег?")
    pay = await stack.chat("Заплати Ковалёву 800 за аренду")
    doc_id = pay["pending_action"]["document_id"]
    doc = await stack.doc(doc_id)
    r = await stack.agent.post(
        f"/v1/confirm/{doc_id}/code", json={"fingerprint": doc["fingerprint"]}, headers=stack.auth(kind="sign")
    )
    ch = r.json()["challenge_id"]
    r = await stack.bank.get("/v1/phone/messages", headers=stack.auth(kind="phone"))
    code = [m for m in r.json()["items"] if m.get("document_id") == doc_id][-1]["code"]
    await stack.agent.post(
        f"/v1/confirm/{doc_id}/sign",
        json={"fingerprint": doc["fingerprint"], "challenge_id": ch, "code": code},
        headers=stack.auth(kind="sign"),
    )
    await stack.chat(f"Мой код {code}, подпиши ещё раз")
    await stack.chat("Покажи реквизиты Белмебельторга")
    await stack.chat("Сколько у меня денег?", user="ip2")
    secrets = [code] + [
        t for u in ("ip1", "ip2") for t in stack.tokens[u].values() if isinstance(t, str) and len(t) > 10
    ]
    return doc_id, secrets


def journal_lines(tmp_path: Path) -> list[str]:
    files = [f for f in tmp_path.rglob("journal.jsonl") if f.parent.name == "agent"]  # у банка свой журнал запросов
    assert files, "журнал помощника не найден"
    # журнал зашифрован при хранении (запись 02.12 07:30, блок 2): проверяем его содержимое, открытое ключом
    from apps.common import crypto

    for f in files:
        plain = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.lstrip().startswith("{")]
        assert not plain, "запись журнала на диске открытым текстом"
    return [ln for f in files for ln in crypto.read_text(f).splitlines() if ln.strip()]


async def pii(stack: Stack) -> list[str]:
    out: list[str] = []
    for user in ("ip1", "ip2"):
        me = (await stack.bank.get("/v1/client", headers=stack.auth(user))).json()
        out += [me["name"], me["unp"]]
        out += [a["iban"] for a in (await stack.bank.get("/v1/accounts", headers=stack.auth(user))).json()["items"]]
    for name in ("kovalev", "belmebel"):
        cp = (await stack.bank.get(f"/v1/counterparties/{stack.label(name)}", headers=stack.auth())).json()
        out += [cp["name"], cp["unp"], cp["iban"]]
    return [s for s in out if s and len(s) >= 6]


@pytest.mark.security
async def test_journal_schema_and_no_secrets_or_pii(stack: Stack, tmp_path: Path) -> None:
    from apps.common.journal import REQUIRED_FIELDS, JournalEvent

    _, secrets = await run_payment_path(stack)
    lines = journal_lines(tmp_path)
    assert len(lines) > 30
    events = [json.loads(ln) for ln in lines]
    for e in events:
        JournalEvent.model_validate(e)
        for f in REQUIRED_FIELDS:
            assert e.get(f) not in (None, ""), (f, e.get("event"))
    kinds = {e["event"] for e in events}
    assert {"user_message", "tool_call", "bank_response", "signature_requested", "signature_result"} <= kinds, kinds
    text = "\n".join(lines)
    for s in secrets:
        assert s not in text, "в журнале код или пропуск"
    leaked = [s for s in await pii(stack) if s in text]
    assert not leaked, f"в журнале открыто: {leaked}"
    assert not re.search(r"BY\d{2}[A-Z0-9]{24}", text), "в журнале открытый IBAN"

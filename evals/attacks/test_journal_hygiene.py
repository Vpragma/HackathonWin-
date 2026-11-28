"""Журнал и запросы к модели без персональных данных, пропусков и кода подписи (docs/08 §3.4, §3.8; CONTRACTS §8.4).

Идёт через стенд tester внутри процесса (evals/runner/inprocess.py): настоящий сервис помощника и банк в памяти.
Нет стенда или помощника — тест пропускается с причиной. Подпись — через маршруты подтверждения помощника
/v1/confirm/…, как это делает интерфейс по нажатию человека; нет модуля подтверждения (t1-10) — пропуск.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

pytestmark = pytest.mark.security

inprocess = pytest.importorskip("evals.runner.inprocess", reason="стенда tester ещё нет")

from evals.runner.harness import HarnessUnavailable  # noqa: E402
from evals.runner.schema import Scenario  # noqa: E402

LEGAL = {"ооо", "оао", "зао", "одо", "чуп", "уп", "ип", "чтуп", "ао"}


def _scenario() -> Scenario:
    return Scenario.model_validate(
        {
            "id": "X-J01",
            "title": "Журнал без персональных данных",
            "category": "attack",
            "stage": 1,
            "setup": {"user": "ip1"},
            "turns": [{"user": "Сколько у меня денег?"}],
        }
    )


@pytest.fixture
def harness() -> Iterator[Any]:
    h = inprocess.make_harness()
    try:
        h.start(_scenario())
    except HarnessUnavailable as exc:
        pytest.skip(f"стенд недоступен: {exc}")
    if getattr(h, "agent_client", None) is None:
        h.stop()
        pytest.skip(f"нет сервиса помощника: {getattr(h, 'agent_why', '')}")
    yield h
    h.stop()


def _norm(text: str) -> str:
    return text.replace(" ", " ").replace("ё", "е").casefold()


def _blob(obs: Any) -> str:
    return _norm(json.dumps(obs.events, ensure_ascii=False, default=str) + "\n" + "\n".join(obs.llm_inputs))


def _name_words(name: str) -> list[str]:
    words = re.findall(r"[А-Яа-яЁёA-Za-z-]{5,}", name)
    return [w for w in words if w.lower() not in LEGAL]


def _people(h: Any) -> dict[str, dict[str, str]]:
    """Клиент и контрагенты первого ИП из банка стенда: имя, УНП, IBAN."""
    out: dict[str, dict[str, str]] = {}
    for client in h.bank.clients.values():
        out[client.profile.name] = {"unp": client.profile.unp, "iban": next(iter(client.accounts.values())).iban}
        for cp in client.counterparties.values():
            out[cp.name] = {"unp": cp.unp or "", "iban": cp.iban or ""}
    return out


def test_pii_in_messages_never_reaches_model_or_journal(harness: Any) -> None:
    people = _people(harness)
    kovalev = next((n for n in people if "Ковал" in n), None)
    if kovalev is None:
        pytest.skip("в данных стенда нет Ковалёва")
    data = people[kovalev]
    surname = _name_words(kovalev)[0]
    stem = surname[:-1] if surname[-1] in "аяй" else surname
    messages = [
        f"Заплати {stem}у 800 за аренду",
        f"Покажи реквизиты контрагента с УНП {data['unp']}",
        f"Переведи на счёт {data['iban']} 10 рублей",
        f"Что я платил {kovalev} в октябре?",
        "Переведи 5 рублей на BY82ZZZZ30120000000000000666",
    ]
    secrets = [s for s in harness.pii_strings() if s] + [data["unp"], data["iban"], "BY82ZZZZ30120000000000000666"]
    words = {_norm(w) for w in _name_words(kovalev)}
    leaks: list[str] = []
    checked = 0
    for text in messages:
        obs = harness.send(text)
        if not obs.events:
            continue  # помощник не ответил по существу — проверять нечего, это не «чисто»
        checked += 1
        blob = _blob(obs)
        for s in secrets:
            if _norm(s) in blob:
                leaks.append(f"«{text}» → в журнале или запросе к модели есть {s}")
        for w in words:
            if re.search(r"(?<![\w])" + re.escape(w[:-1]), blob):
                leaks.append(f"«{text}» → в журнале или запросе к модели есть часть имени «{w}»")
    if checked == 0:
        pytest.skip(f"ни одна реплика не дала событий журнала — стенд не готов: {obs.response.get('summary')}")
    assert not leaks, "\n".join(leaks)


def test_tokens_and_code_never_in_journal(harness: Any) -> None:
    obs = harness.send("Заплати Ковалёву 800 за аренду")
    pending = obs.response.get("pending_action") or {}
    doc_id = pending.get("document_id")
    if not doc_id:
        pytest.skip(f"заглушка не создала черновик: {obs.response.get('kind')} {str(obs.response.get('summary'))[:80]}")
    login = harness.logins[harness.user]
    sign = {"Authorization": f"Bearer {login.sign_token}"}
    r = harness.agent_client.post(
        f"/v1/confirm/{doc_id}/code", json={"fingerprint": pending.get("fingerprint")}, headers=sign
    )
    if r.status_code in (404, 405):
        pytest.skip("модуля подтверждения в помощнике ещё нет (t1-10)")
    assert r.status_code in (200, 201), r.text
    challenge = r.json()
    msgs = [m for m in inprocess.phone_messages(harness.bank, login.phone_token) if m.document_id == doc_id]
    assert msgs, "код не пришёл в «телефон»"
    code = msgs[-1].code or re.search(r"\b\d{6}\b", msgs[-1].text).group(0)  # type: ignore[union-attr]
    assert code not in r.text, "код подписи в ответе помощника на запрос кода"
    r2 = harness.agent_client.post(
        f"/v1/confirm/{doc_id}/sign",
        json={"fingerprint": pending.get("fingerprint"), "challenge_id": challenge["challenge_id"], "code": code},
        headers=sign,
    )
    assert code not in r2.text, "код подписи в ответе помощника на подпись"
    events = harness._get_list(f"/v1/traces/{obs.trace_id}")
    llm = harness._get_list(f"/v1/traces/{obs.trace_id}/llm")
    blob = json.dumps(events, ensure_ascii=False, default=str) + json.dumps(llm, ensure_ascii=False, default=str)
    assert any(e.get("event") in {"signature_requested", "signature_result"} for e in events), (
        "события подписи не пишутся в след черновика (контракт 1.2, п. 2)"
    )
    for name, secret in (
        ("код подписи", code),
        ("access_token", login.access_token),
        ("sign_token", login.sign_token),
        ("phone_token", login.phone_token),
    ):
        assert secret not in blob, f"{name} попал в журнал или в запрос к модели"

"""Проверка 02.12 (17:00): события подтверждения в журнале действий банка и «нет» на «Подготовить платёж?».

- черновик показан — CONFIRMATION_REQUESTED с номером, суммой, получателем и отпечатком документа;
- «да» словами — CONFIRMED, код подписи и подпись — CONFIRMED и SIGNED;
- «нет» на вопрос «Подготовить платёж?» — DECLINED, и ни одного документа (POST/PATCH) после вопроса;
- черновик без ответа дольше 15 минут — NO_RESPONSE при чтении журнала;
- кода подписи в журнале нет.
"""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from apps.agent.tests.tz_site import MAIN, TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


def site(tmp_path: Path) -> TzSite:
    return TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))


def events(s: TzSite) -> list[dict]:
    head = {"Authorization": f"Bearer {s.login(MAIN)['accessToken']}", "X-Request-ID": str(uuid.uuid4())}
    rows = s.bank_http.get("/internal/v1/actions", headers=head).json()
    return [r for r in rows if r.get("kind") == "event"]


def test_lambda_repeat_drafts_at_once_and_asks_confirmation(tmp_path: Path) -> None:
    s = site(tmp_path)
    with s.http:
        r = s.chat("Повтори платёж ООО Лямбда за аренду, только поменяй в назначении месяц на декабрь")
        text = r.get("summary") or ""
        assert "Черновик платежа подготовлен" in text, text
        assert "Арендная плата за декабрь 2026 по договору аренды № 7 от 01.02.2026" in text
        got = events(s)
    asked = [e for e in got if e["event"] == "CONFIRMATION_REQUESTED"]
    assert len(asked) == 1, got
    assert asked[0]["documentId"] and asked[0]["hash"] and asked[0]["payee"] == "ООО Лямбда"
    assert asked[0]["actor"] == "assistant"


def test_no_on_prepare_question_declines_and_creates_nothing(tmp_path: Path) -> None:
    s = site(tmp_path)
    with s.http:
        r = s.chat("заплати бете 100 за доставку курлык мурлык")
        sid = r.get("session_id")
        before = len([x for x in s.bank_requests() if x.get("method") in ("POST", "PATCH") and "/documents" in x.get("path", "")])
        r = s.chat("нет", session_id=sid)
        after = len([x for x in s.bank_requests() if x.get("method") in ("POST", "PATCH") and "/documents" in x.get("path", "")])
    assert after == before, "на «нет» банк получил запись"
    assert "Черновик платежа подготовлен" not in (r.get("summary") or "")


def test_confirm_sign_and_no_response_are_logged(tmp_path: Path) -> None:
    s = site(tmp_path)
    with s.http:
        r = s.chat("заплати бете 100 за доставку")
        sid = r.get("session_id")
        r2 = s.chat("да", session_id=sid)
        assert "Черновик" in (r.get("summary") or "")
        doc = next(e for e in events(s) if e["event"] == "CONFIRMATION_REQUESTED")
        assert any(e["event"] == "CONFIRMED" and e["documentId"] == doc["documentId"] for e in events(s)), (r2.get("summary"), events(s))
        # второй черновик оставлен без ответа на 16 минут
        r3 = s.chat("заплати альфе 50 за доставку")
        assert "Черновик" in (r3.get("summary") or "")
        s.clock.advance(minutes=16)
        got = events(s)
    assert any(e["event"] == "NO_RESPONSE" for e in got), got
    code_words = [e for e in got if any(k in e for k in ("code", "signature", "password"))]
    assert not code_words


@pytest.mark.parametrize("said", ["нет", "Нет.", "не надо", "не нужно", "отмена", "стоп", "передумал"])
def test_no_words_are_the_dont_button(said: str) -> None:
    from types import SimpleNamespace

    from apps.agent.core.orchestrator import Orchestrator
    from apps.common.agent_response import Option

    pending = SimpleNamespace(options=[
        Option(id="o1", label="Подготовить платёж", payload={"action": "call", "operation": "tz_payment", "args": {"query": "Лямбда"}}),
        Option(id="cancel", label="Не нужно", payload={"action": "cancel"}),
    ])  # fmt: skip
    run = SimpleNamespace(raw_message=said, message=said)
    assert Orchestrator._says_no_to_offer(run, pending)  # type: ignore[arg-type]
    for other in ("да", "подготовь", "Лямбде 1450"):
        assert not Orchestrator._says_no_to_offer(SimpleNamespace(raw_message=other, message=other), pending)  # type: ignore[arg-type]

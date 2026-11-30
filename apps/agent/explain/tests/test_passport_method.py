"""Паспорт говорит, как документ подписали на деле (круг живых проверяющих, А8): кодом — значит, кодом."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from apps.agent.explain.views.build import confirmation_from

AT = datetime(2026, 11, 30, 15, 16, tzinfo=UTC)


def event(challenge_id: str | None, status: str = "ok") -> SimpleNamespace:
    return SimpleNamespace(
        event="signature_result", status=status, document_id="doc_1", ts=AT,
        input={"document_id": "doc_1", "challenge_id": challenge_id},
    )  # fmt: skip


def doc(rule: str, signed: bool = True) -> SimpleNamespace:
    history = [SimpleNamespace(status="SIGNED", at=AT)] if signed else []
    return SimpleNamespace(id="doc_1", confirmation=rule, status_history=history)


@pytest.mark.parametrize(
    ("challenge", "rule", "method"),
    [
        ("ch_1", "button", "code"),  # снимок 9: заявку на карту подписали кодом, а паспорт говорил «кнопкой»
        ("ch_1", "code", "code"),
        (None, "button", "button"),
    ],
)
def test_method_is_what_happened(challenge: str | None, rule: str, method: str) -> None:
    got = confirmation_from([event(challenge)], doc(rule), "user_1")
    assert got is not None and got.method == method


def test_failed_attempt_is_not_a_signature() -> None:
    assert confirmation_from([event("ch_1", status="error")], doc("button", signed=False), "user_1") is None


def test_signed_elsewhere_follows_the_rule_of_the_bank() -> None:
    got = confirmation_from([], doc("button"), "user_1")
    assert got is not None and got.method == "button"

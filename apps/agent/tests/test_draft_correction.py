"""Поправка только что подготовленного документа (docs/13, раздел 2; класс К1 разбора корпуса 29.11):
«нет, не 300, а 350», «давай 900», «и назначение другое: …», «не ему, а Алексею» — код отменяет прежний
неподписанный черновик и готовит новый с исправленным полем. Без вопроса «отменить и создать новый?».
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from apps.agent.core import intent
from apps.agent.tests.conftest import Service, make_service


@pytest.mark.parametrize(
    ("said", "fix"),
    [
        ("нет, не 300, а 350", {"amount": Decimal("350")}),
        ("давай 900", {"amount": Decimal("900")}),
        ("нет, 1500", {"amount": Decimal("1500")}),
        ("лучше 300", {"amount": Decimal("300")}),
        ("сумму поменяй на 3200", {"amount": Decimal("3200")}),
        ("нет, 70", {"amount": Decimal("70")}),
        ("и назначение другое: аренда за декабрь 2026", {"purpose": "аренда за декабрь 2026"}),
        ("не ему, а алексею савицкому", {"recipient": "алексею савицкому"}),
        ("ой не тому, стройдревпрому", {"recipient": "стройдревпрому"}),
        ("нет, всё-таки алексею", {"recipient": "алексею"}),
        ("нет, послезавтра", {"when": "послезавтра"}),
    ],
)
def test_correction_is_recognized(said: str, fix: dict) -> None:
    assert intent.draft_correction(said) == fix


@pytest.mark.parametrize(
    "said",
    [
        "заплати ковалёву 900",
        "нет, не надо",
        "не 300",
        "сколько у меня денег?",
        "спасибо",
        "отмени его",
        # новое дело с суммой — не поправка прежнего документа (сценарий N-66, фраза по-белорусски)
        "Зрабі датэрміновае пагашэнне крэдыту на 700, сократи срок",
        "давай налог на 300",
    ],
)
def test_not_a_correction(said: str) -> None:
    assert intent.draft_correction(said) is None


@pytest.fixture
def svc(tmp_path: Path) -> Service:
    return make_service(tmp_path)


def test_amount_correction_replaces_draft_without_question(svc: Service) -> None:
    first = svc.chat("Заплати Ковалёву 300 за аренду")
    assert first["kind"] == "confirmation_required"
    old = first["pending_action"]["document_id"]
    fixed = svc.chat("нет, не 300, а 350", session_id=first["session_id"])
    assert fixed["kind"] == "confirmation_required", fixed["summary"]
    new = fixed["pending_action"]["document_id"]
    assert new != old
    docs = svc.documents()
    assert docs[old].status == "CANCELLED"
    assert docs[new].amount == Decimal("350.00")
    assert docs[new].fields.counterparty_id == docs[old].fields.counterparty_id


def test_purpose_correction_keeps_amount_and_payee(svc: Service) -> None:
    first = svc.chat("Заплати Ковалёву 800 за аренду")
    fixed = svc.chat("и назначение другое: аренда за декабрь 2026", session_id=first["session_id"])
    assert fixed["kind"] == "confirmation_required", fixed["summary"]
    doc = svc.documents()[fixed["pending_action"]["document_id"]]
    assert doc.amount == Decimal("800.00")
    assert "декабрь 2026" in (doc.fields.purpose or "")

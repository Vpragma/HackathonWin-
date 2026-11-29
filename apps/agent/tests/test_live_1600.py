"""Переписка человека 29.11.2026, 16:00 (work/human/2026-11-29-1600-live-dialog.md): шесть замечаний.

1–2. После объяснения отказа ответ заканчивается действием, которое можно нажать; помощник обещает только то, что
     умеет; «Подготовь платёж заново по документу № N» делает код: сумма и назначение — из документа.
3–4. «Как мне сэкономить?» — тест рядом с операцией (apps/agent/tools/money/tests/test_money_ops.py).
5.   Без «Готово» и склеек «Заявка на карту Бизнес-карта».
     Ответ, почти дословно повторяющий прошлый, — повод для одного повтора с указанием сделать следующий шаг.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.agent.core import intent
from apps.agent.core.orchestrator import Orchestrator
from apps.agent.llm.base import LLMMessage
from apps.agent.tests.conftest import Service, make_service
from apps.agent.tools.money.drafts import card_accusative


@pytest.fixture
def svc(tmp_path: Path) -> Service:
    return make_service(tmp_path)


def test_rejected_answer_ends_with_next_step(svc: Service) -> None:
    resp = svc.chat("Почему отклонили платёж № 49 и что делать?")
    assert resp["kind"] == "answer", resp["summary"]
    assert "Реквизиты получателя в справочнике" in resp["summary"]
    assert "могу сделать это сам" not in resp["summary"]
    items = (resp.get("view") or {}).get("items") or []
    assert items and items[0]["action_text"] == "Подготовь платёж заново по документу № 49"
    assert items[0]["action_label"].startswith("Подготовить платёж заново")


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("Подготовь платёж заново по документу № 49", "49"),
        ("повтори платёж № 49 ещё раз", "49"),
        ("создай такой же платёж, как № 165", "165"),
    ],
)
def test_repeat_by_document_number_is_understood(said: str, number: str) -> None:
    assert intent.repeat_document(said) == {"document_number": number}


@pytest.mark.parametrize("said", ["покажи платёж № 49", "отмени платёж № 49", "заплати Ковалёву 800"])
def test_not_a_repeat(said: str) -> None:
    assert intent.repeat_document(said) is None


def test_repeat_by_document_prepares_new_draft_with_same_amount_and_purpose(svc: Service) -> None:
    before = set(svc.documents())
    resp = svc.chat("Подготовь платёж заново по документу № 49")
    assert resp["kind"] == "confirmation_required", resp["summary"]
    new = [d for i, d in svc.documents().items() if i not in before]
    assert len(new) == 1
    doc = new[0]
    assert doc.amount == Decimal("300.00")
    assert doc.fields is not None and doc.fields.purpose == "Оплата за ремонт"
    assert doc.fields.counterparty_id == "cp_belmebelservis"


def test_card_application_is_said_without_gluing() -> None:
    assert card_accusative("Бизнес-карта «Поездки»") == "бизнес-карту «Поездки»"
    assert card_accusative("Карта «Старт»") == "карту «Старт»"


def test_answer_repeating_previous_is_caught() -> None:
    previous = (
        "Платёж № 166 на 640,00 BYN получателю ООО «ЛакКраска» отклонили из-за неверных реквизитов: банк не смог "
        "сопоставить их с получателем."
    )
    again = (
        "Платёж № 166 на 640,00 BYN получателю ООО «ЛакКраска» от 28.11.2026 отклонён банком: неверные реквизиты "
        "получателя, банк не смог сопоставить их."
    )
    run = SimpleNamespace(
        session=SimpleNamespace(
            history=[LLMMessage(role="user", content="почему"), LLMMessage(role="assistant", content=previous)],
            labeler=SimpleNamespace(unmask_text=lambda t: t),
        )
    )
    assert Orchestrator._repeats_previous_answer(run, again)  # type: ignore[arg-type]
    assert not Orchestrator._repeats_previous_answer(run, "Пожалуйста!")  # type: ignore[arg-type]
    other = "Реквизиты получателя в справочнике: BY44 XYAS 3012 0000 0000 0000 0004, Банк «Ясень», УНП 993000010."
    assert not Orchestrator._repeats_previous_answer(run, other)  # type: ignore[arg-type]

"""Подсказка следующего шага — по ответу, и каждую помощник понимает сам, без модели (круг 2 проверяющих, 26)."""

# ruff: noqa: E501  — длинные строки: фразы

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.tests.test_button_chains import Talk
from apps.agent.admin.tests.test_button_chains_b import SiteB

UI = json.loads((Path(__file__).resolve().parents[3] / "texts" / "ui.ru.json").read_text(encoding="utf-8"))
REPLIES = UI["v6"]["replies"]
PHRASES = sorted({p for key in ("pay", "read") for p in REPLIES[key]} | {p for x in REPLIES["after"].values() if isinstance(x, list) for p in x})


def from_answer(answer: dict) -> list[str]:
    """Так же, как экран: сумма и следующий за ней срок из календаря (apps/web/src/chat/nextReplies.ts)."""
    out = []
    facts = answer["facts"]
    for f, due in zip(facts, facts[1:], strict=False):
        if f["kind"] == "money" and due["kind"] == "date":
            what = "fszn" if "фсзн" in f["label"].lower() else "tax" if "налог" in f["label"].lower() else "other"
            out.append(REPLIES["tax"].format(what=REPLIES["tax_what"][what], amount=f"{f['value']} {f['unit']}", date=due["value"]).replace("\u00a0", " "))
    return out


def documents(svc) -> dict:
    return svc.bank.clients["cl_main"].documents


def test_every_tax_under_the_answer_is_prepared_by_its_button(svc):
    asked = svc.chat("Какие налоги платить?")
    buttons = from_answer(asked)
    assert len(buttons) == 2, buttons
    for button, title in zip(buttons, ("Взносы в ФСЗН за ноябрь", "Подоходный налог за IV квартал 2026"), strict=True):
        answer = svc.chat(button, session_id=asked["session_id"])
        assert answer["kind"] == "confirmation_required", (button, answer["summary"])
        assert [s["operation"] for s in answer["steps"]] == ["create_budget_payment"]
        doc = documents(svc)[answer["pending_action"]["document_id"]]
        assert doc.fields.purpose.startswith(title) and Decimal(doc.amount) == Decimal(answer["facts"][1]["raw"])


@pytest.mark.parametrize("button", ["Подготовить налог на 999,00 BYN до 15.12.2026", "Подготовить налог на 290,00 BYN до 16.12.2026", "Подготовить налог на 290,00 BYN до 45.12.2026"])
def test_no_such_line_in_the_calendar_no_draft_by_this_road(svc, button):
    """Суммы или срока в календаре нет — код ничего не угадывает."""
    before = len(documents(svc))
    answer = svc.chat(button)
    assert "create_budget_payment" not in [s["operation"] for s in answer["steps"]]
    assert len(documents(svc)) == before


@pytest.mark.parametrize("phrase", PHRASES)
def test_every_suggestion_is_understood_without_a_model(svc, phrase):
    answer = svc.chat(phrase)
    assert answer["kind"] in ("answer", "confirmation_required"), (phrase, answer["kind"], answer["summary"])
    assert answer["steps"], (phrase, answer["summary"])


# --- настоящие банки, гость сайта ---------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def both(tmp_path_factory):
    site = SiteB(tmp_path_factory.mktemp("next"))
    site.bank_a = TestClient(site.banks["a"])
    with site.client:
        yield site


@pytest.mark.parametrize("bank", ["a", "b"])
def test_tax_button_works_in_both_banks(both, bank):
    got = (both.bank_a if bank == "a" else both.bank_client).post("/v1/auth/guest-login", json={}).json()
    talk = Talk(both, got["access_token"], bank="b" if bank == "b" else "")
    asked = talk.send("Какие налоги платить?")
    buttons = from_answer(asked)
    assert buttons, asked["summary"]
    done = talk.send(buttons[0])
    assert done["kind"] == "confirmation_required", (buttons[0], done["summary"], done.get("error"))
    assert [s["operation"] for s in done["steps"]] == ["create_budget_payment"]
    amount = buttons[0].split(" на ", 1)[1].split(" до ")[0]
    assert amount in done["summary"].replace("\u00a0", " "), (buttons[0], done["summary"])

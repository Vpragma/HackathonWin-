"""Операция 34 «Сводка дня»: только факты из банка, каждое число — факт, итог собирает код."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest

from apps.agent.tools.wave2.stub_rules import match
from apps.agent.tools.wave2.tests.conftest import Harness
from apps.common.bank import DocStatus

D = Decimal
TODAY = date(2026, 11, 25)
pytestmark = pytest.mark.e2e
NUMBER = re.compile(r"\d[\d\u00a0 ]*(?:[.,]\d+)*")
SPACES = re.compile(r"[\u00a0 ]")
NOT_DIGIT = re.compile(r"[^0-9,.]")


async def test_digest_matches_bank_data(h: Harness) -> None:
    r = await h.run("daily_digest")
    assert r.status == "ok" and r.keep_template
    accounts = await h.inner.list_accounts()
    acc = next(a for a in accounts if a.is_default)
    rows = await h.inner.list_transactions(acc.id, TODAY, TODAY)
    income = sum((t.amount for t in rows if t.direction == "credit"), D("0"))
    expense = sum((t.amount for t in rows if t.direction == "debit"), D("0"))
    assert D(h.fact(r, "Поступления за день").raw) == income
    assert D(h.fact(r, "Списания за день").raw) == expense
    assert D(h.fact(r, "Доступно сейчас").raw) == (await h.inner.get_balance(acc.id)).available
    docs = await h.inner.list_documents(limit=100)
    waiting = [d for d in docs if d.status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE)]
    assert int(h.fact(r, "Документов ждёт подписи").raw) == len(waiting)
    assert h.fact(r, "Дата сводки").raw == TODAY.isoformat()
    assert r.summary_lines[0].endswith("25.11.2026")


async def test_every_number_in_digest_is_a_fact(h: Harness) -> None:
    """Р-17: в строках итога нет числа, которого нет среди фактов."""
    r = await h.run("daily_digest")
    facts = [h.facts.by_id(fid) for fid in r.fact_ids]
    known = {NOT_DIGIT.sub("", f.value) for f in facts}
    labels = " ".join(f.label for f in facts)  # название платежа из календаря («…за ноябрь 2026») — в подписи факта
    for line in r.summary_lines:
        for number in NUMBER.findall(line):
            clean = SPACES.sub("", number).rstrip(".,")
            assert clean in known or clean in labels, (number, line)


async def test_digest_names_nearest_obligation_from_calendar(h: Harness) -> None:
    r = await h.run("daily_digest")
    obligations = [o for o in await h.inner.list_obligations(TODAY, date(2027, 1, 9)) if o.status != "paid"]
    if not obligations:
        pytest.skip("в данных этого банка нет обязательных платежей на горизонте")
    nearest = min(obligations, key=lambda o: (o.due_date, o.id))
    assert D(h.fact(r, "Ближайший обязательный платёж").raw) == nearest.amount  # сумма — из календаря банка
    assert h.fact(r, "Срок ближайшего обязательного платежа").raw == nearest.due_date.isoformat()
    assert any(nearest.title in line for line in r.summary_lines)


def test_digest_phrases_reach_the_operation() -> None:
    for phrase in ("Что нового за день?", "Есть что важное на сегодня?", "Што новага за дзень?", "Покажи сводку дня"):
        assert match(phrase) == ("daily_digest", {}), phrase

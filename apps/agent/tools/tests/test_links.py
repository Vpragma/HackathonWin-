"""Ссылка «Выписка» из ответа ведёт к тем же операциям (круг живых проверяющих, А6)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest

from apps.agent.tools.links import statement_link


def test_link_carries_the_filter_and_no_names() -> None:
    url = statement_link(
        date(2026, 9, 1), date(2026, 11, 30), query="аренда", direction="debit", amount=Decimal("800"),
        counterparty_id="cp_kovalev", account_id="acc_main_byn",
    )  # fmt: skip
    path = urlsplit(url)
    assert path.path == "/statement"
    assert parse_qs(path.query) == {
        "from": ["2026-09-01"], "to": ["2026-11-30"], "q": ["аренда"], "dir": ["debit"], "amount": ["800.00"],
        "payee": ["cp_kovalev"], "account": ["acc_main_byn"],
    }  # fmt: skip
    assert statement_link(date(2026, 9, 1), date(2026, 9, 2)) == "/statement?from=2026-09-01&to=2026-09-02"
    assert statement_link(date(2026, 9, 1), date(2026, 9, 2), category="tax").endswith("&category=tax")


async def test_link_of_a_category_answer_keeps_the_category(h) -> None:
    """Круг 2, п. 74: ответ об аренде — и выписка по ссылке об аренде, а не обо всех тратах."""
    res = await h.run("search_transactions", period="за год", category="аренда", direction="debit")
    assert res.data_for_model["count"] > 0 and res.view is not None
    assert parse_qs(urlsplit(res.view.link_url).query)["category"] == ["rent"]


@pytest.mark.parametrize(
    "args",
    [
        {"period": "за три месяца"},
        {"period": "за три месяца", "direction": "debit"},
        {"period": "за три месяца", "query": "Ковалёву"},
        {"period": "за год", "amount": "800"},
    ],
)
async def test_link_opens_exactly_the_rows_of_the_answer(h, args) -> None:
    res = await h.run("search_transactions", **args)
    assert res.data_for_model["count"] > 0
    if res.view is None:
        return  # одна-две операции показаны целиком, ссылки нет
    q = {k: v[0] for k, v in parse_qs(urlsplit(res.view.link_url).query).items()}
    rows = await h.ctx().gw.list_transactions(
        q["account"], date.fromisoformat(q["from"]), date.fromisoformat(q["to"]), query=q.get("q"),
        direction=q.get("dir"), counterparty_id=q.get("payee"),
        amount_min=Decimal(q["amount"]) if "amount" in q else None,
        amount_max=Decimal(q["amount"]) if "amount" in q else None, limit=1000,
    )  # fmt: skip
    if ":" not in (res.view.link_label or ""):
        assert len(rows) == res.data_for_model["count"]
    else:
        assert 0 < len(rows) < res.data_for_model["count"]

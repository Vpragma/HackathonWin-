"""Ревизия второй волны глазами жюри (tf530): пять заметных провалов — на каждый тест на банке А."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.agent.tools.wave2.tests.conftest import Harness

D = Decimal
pytestmark = pytest.mark.e2e


def norm(text: str) -> str:
    return text.replace("\u00a0", " ")


async def test_1_deposit_bigger_than_available_creates_nothing(h: Harness) -> None:
    r = await h.run("create_deposit_order", amount="5 000", term="на месяц")
    assert r.status == "error" and r.document is None and r.error.code == "INSUFFICIENT_FUNDS"
    assert D(h.fact(r, "Не хватает").raw) == D("129.60")
    drafts = [d for d in await h.inner.list_documents_by_type("deposit_order") if d.status.value == "DRAFT"]
    assert drafts == []  # в истории есть исполненная заявка, новой — нет


async def test_1b_transfer_and_fx_also_check_money(h: Harness) -> None:
    r = await h.run("create_own_transfer", amount="5 000", personal_income=True)
    assert r.status == "error" and r.document is None
    r = await h.run("create_fx_order", currency="USD", amount="2000")  # 6 020,00 BYN > 4 870,40
    assert r.status == "error" and r.document is None


async def test_2_batch_one_debit_in_chat_and_document(h: Harness) -> None:
    r = await h.run("create_payment_batch", period="до пятницы", keep_min="2 000")
    doc = r.document
    lines = [norm(x) for x in r.summary_lines]
    # «Подготовил … Осталось подписать» — одна строка о документе (переписка 16:00, замечание 5)
    assert sum(1 for x in lines if x.startswith("Подготовил")) == 1
    assert any("1 644,90 BYN + комиссия 4,80 BYN = спишется 1 649,70 BYN" in x for x in lines)
    assert doc.total_debit == D("1649.70") and "1 649,70" in norm(r.brief)


@pytest.mark.parametrize(("op", "args"), [
    ("forecast_balance", {}), ("analyze_cashflow", {"period": "в прошлом месяце"}), ("export_statement", {}),
    ("reconcile_counterparty", {"counterparty_id": "cp_belmebeltorg"}), ("create_certificate_request", {}),
])  # fmt: skip
async def test_3_reads_have_no_debit_account_assumption(h: Harness, op: str, args: dict) -> None:
    r = await h.run(op, **args)
    assert not [a for a in r.assumptions if a.kind == "account"], [a.text for a in r.assumptions]


async def test_3b_analytics_has_no_zero_lines(h: Harness) -> None:
    r = await h.run("analyze_cashflow", period="в прошлом месяце")
    assert not any(norm(x).endswith("0,00 BYN") and "— 0,00" in norm(x) for x in r.summary_lines)
    assert not any("поступило 0,00" in norm(x) for x in r.summary_lines)


async def test_4_forecast_counts_acquiring_and_says_so(h: Harness) -> None:
    r = await h.run("forecast_balance", until="2026-11-30")
    assert D(h.fact(r, "Ожидаемые поступления по эквайрингу").raw) > 0
    assert any("эквайринг" in x for x in r.summary_lines)


async def test_5_repeat_as_in_october(h: Harness) -> None:
    r = await h.run("repeat_payment", counterparty_id="cp_kovalev", period="октябрь")
    assert h.fact(r, "Образец").raw.startswith("2026-10")
    assert not any("период не назван" in a.text for a in r.assumptions)


async def test_5b_credit_is_not_called_overdraft_and_operator_not_yet_passed(h: Harness) -> None:
    r = await h.run("create_credit_request", kind="credit")
    assert "кредит" in r.brief and "овердрафт" not in r.brief.lower()
    r = await h.run("handoff_to_operator")
    # разговор в очередь сотрудников ставит ядро (этап 15.1); сама операция говорит только о том, что сделала
    assert "Передал" not in r.brief and r.brief == "Подготовил обращение к сотруднику банка."


@pytest.mark.parametrize(("op", "args"), [
    ("create_own_transfer", {"amount": "2 000", "personal_income": True}),
    ("create_salary_payment", {}),
    ("create_fx_order", {"currency": "USD", "amount": "500"}),
    ("create_deposit_order", {"amount": "1 000", "term": "на месяц"}),
])  # fmt: skip
async def test_5c_money_drafts_say_what_remains(h: Harness, op: str, args: dict) -> None:
    r = await h.run(op, **args)
    assert r.status == "ok", r.error
    assert any("останется" in x.lower() for x in r.summary_lines)
    after = D(h.fact(r, "Останется на счёте").raw)
    total = r.document.total_debit if r.document.total_debit is not None else r.document.amount
    assert after == D("4870.40") - total if r.document.currency.value == "BYN" else after >= 0

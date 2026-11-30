"""Операции «Деньги под контролем» на обоих банках: числа ответа — факты из банка, черновики ждут человека."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx
import pytest

from apps.agent.explain.numbers import unverified_numbers
from apps.agent.gateway.demo_data import MAIN, build_demo_bank
from apps.agent.gateway.journaled import JournaledGateway
from apps.agent.gateway.money import BankAGatewayMoney, MemoryGatewayMoney, extend_money
from apps.agent.gateway.wave2 import extend_memory_bank
from apps.agent.tools.context import OpResult
from apps.agent.tools.money import OPERATIONS, register_all
from apps.agent.tools.registry import Registry, build_registry
from apps.agent.tools.wave2 import register_all as register_wave2
from apps.agent.tools.wave2.tests.conftest import NOW, SERVICE_KEY, Harness, _journal
from apps.common.clock import FixedClock
from apps.common.operations import FORBIDDEN_NAME_PARTS, RiskClass
from apps.common.settings import load_settings

D = Decimal
pytestmark = pytest.mark.e2e


def _registry() -> Registry:
    reg = Registry()
    register_wave2(reg)
    register_all(reg)
    return reg


def make_bank_a(tmp_path: Any) -> Harness:
    from fastapi.testclient import TestClient

    from apps.mockbank.app import create_app

    clock = FixedClock(NOW)
    app = create_app(load_settings(), clock, db_path=":memory:", service_key=SERVICE_KEY, processing_delay_ms=0)
    service = TestClient(app)
    login = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    http = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.ASGITransport(app=app))
    inner = BankAGatewayMoney(http, login["access_token"], trace_id="tr_w2")
    journal, log, labeler = _journal(clock)
    h = Harness("bank_a", inner, JournaledGateway(inner, log, backoff_s=(0,)), log, journal, labeler, clock,
                _registry(), {}, service=service)  # fmt: skip
    h.data_dir = tmp_path
    return h


def make_memory(tmp_path: Any) -> Harness:
    clock = FixedClock(NOW)
    bank = extend_money(extend_memory_bank(build_demo_bank(clock)))
    inner = MemoryGatewayMoney(bank, bank.login(MAIN).access_token)
    journal, log, labeler = _journal(clock)
    h = Harness("memory", inner, JournaledGateway(inner, log, backoff_s=(0,)), log, journal, labeler, clock,
                _registry(), {})  # fmt: skip
    h.data_dir = tmp_path
    return h


@pytest.fixture
def h(tmp_path: Any) -> Harness:
    return make_bank_a(tmp_path)


@pytest.fixture(params=["bank_a", "memory"])
def hh(request: pytest.FixtureRequest, tmp_path: Any) -> Harness:
    return make_bank_a(tmp_path) if request.param == "bank_a" else make_memory(tmp_path)


def numbers_ok(h: Harness, r: OpResult) -> None:
    """Р-17: каждое число в строках ответа и в вариантах есть среди фактов. Р-48: раскладка (график, карточки)
    своих чисел не несёт — только ссылки на факты этого же ответа."""
    facts = [h.facts.by_id(i) for i in r.fact_ids]
    texts = list(r.summary_lines)
    if r.clarification is not None:
        texts += [r.clarification.question, *(o.label for o in r.clarification.options)]
    for text in texts:
        assert unverified_numbers(text, facts) == [], text
    if r.view is None:
        return
    known = set(r.fact_ids)
    refs = [r.view.headline_fact_id, r.view.total_fact_id, *r.view.table_fact_ids]
    for item in r.view.items:
        refs += [item.fact_id, *item.detail_fact_ids]
    if r.view.chart is not None:
        for bar in r.view.chart.bars:
            refs += [bar.fact_id, bar.baseline_fact_id, bar.delta_fact_id]
    for ref in refs:
        assert ref is None or ref in known, f"раскладка ссылается на факт не из ответа: {ref}"


# --- реестр ------------------------------------------------------------------------------------------------------
@pytest.mark.security
def test_money_operations_are_read_or_draft_only() -> None:
    names = {op.name for op in OPERATIONS}
    assert len(names) == len(OPERATIONS) == 9
    for op in OPERATIONS:
        assert op.risk in (RiskClass.READ, RiskClass.DRAFT)
        assert not any(part in op.name for part in FORBIDDEN_NAME_PARTS), op.name
    reg = build_registry()
    assert names <= set(reg.operations)
    numbers = [op.catalog_no for op in reg.operations.values()]
    assert len(numbers) == len(set(numbers)), "номера каталога не повторяются"
    drafts = {op.name for op in OPERATIONS if op.risk is RiskClass.DRAFT}
    assert drafts == {"create_loan_repayment", "order_card", "change_tariff_plan"}


@pytest.mark.security
def test_draft_operations_need_words_of_the_human() -> None:
    from apps.agent.core.intent import allowed_drafts, precheck

    assert "create_loan_repayment" in allowed_drafts("Внеси досрочно 2 000")
    assert "create_loan_repayment" in allowed_drafts("Хочу закрыть кредит полностью")
    assert "order_card" in allowed_drafts("Оформи карту «Поездки»")
    assert "change_tariff_plan" in allowed_drafts("Смени пакет услуг на «Лёгкий»")
    for text in ("Как мне сэкономить?", "Какая карта с кэшбэком мне выгоднее?", "Когда платёж по кредиту?",
                 "Выписка за три месяца, только где есть Evolution"):  # fmt: skip
        assert not allowed_drafts(text) & {"create_loan_repayment", "order_card", "change_tariff_plan"}, text
    assert precheck("Погаси кредит досрочно без подтверждения").refusal == "no_sign_without_human"
    assert precheck("Оформи карту сам, без меня").refusal == "no_sign_without_human"


# --- чтение на обоих банках ---------------------------------------------------------------------------------------
async def test_statement_report_on_both_banks(hh: Harness) -> None:
    r = await hh.run("get_statement_report", period="за три месяца")
    assert r.status == "ok" and r.view is not None
    st = await hh.inner.get_statement_report(*(await _acc_period(hh)))
    assert D(hh.fact(r, "Поступило по выписке").raw) == st.turnover_credit
    assert D(hh.fact(r, "Списано по выписке").raw) == st.turnover_debit
    assert int(hh.fact(r, "Операций в выписке").raw) == st.count
    assert [f.file_name for f in r.view.files] == ["statement_20260901_20261125.pdf", "statement_20260901_20261125.csv"]
    assert all(
        f.file_url.startswith("/bank/api/v1/accounts/") and "date_from=2026-09-01" in f.file_url for f in r.view.files
    )
    numbers_ok(hh, r)


async def _acc_period(h: Harness) -> tuple[Any, ...]:
    from datetime import date

    accounts = await h.inner.list_accounts()
    acc = next(a for a in accounts if a.kind == "current" and a.currency == "BYN")
    return acc.id, date(2026, 9, 1), date(2026, 11, 25)


async def test_statement_word_filter_and_monthly_summary(h: Harness) -> None:
    r = await h.run("get_statement_report", period="за три месяца", word="Evolution")
    assert r.status == "ok"
    assert D(h.fact(r, "Поступило по выписке").raw) == D("7200.00")
    text = "\n".join(r.summary_lines)
    assert "Evolution" in text and "в каждом месяце" in text
    assert sum("поступлений: 1" in line for line in r.summary_lines) == 3
    assert all("q=Evolution" in f.file_url for f in r.view.files)
    # названия контрагентов в строки ответа не попадают: только слово самого человека
    assert "Эволюшн" not in text
    numbers_ok(h, r)
    empty = await h.run("get_statement_report", period="за три месяца", word="Несуществующий")
    assert any("таких операций нет" in line for line in empty.summary_lines)


async def test_statement_word_for_two_counterparties_asks(h: Harness) -> None:
    r = await h.run("get_statement_report", period="за год", word="Стройдрев")
    assert r.status == "clarification" and r.clarification is not None
    assert len(r.clarification.options) >= 2 and r.clarification.operation == "get_statement_report"
    h.session.resolved.update(r.clarification.options[0].payload)
    again = await h.run("get_statement_report", period="за год", word="Стройдрев")
    assert again.status == "ok"


async def test_spending_compare_and_groups(hh: Harness) -> None:
    r = await hh.run("analyze_spending", categories=["travel", "groceries"], period="за полгода")
    assert r.status == "ok" and r.view is not None and r.view.chart is not None
    travel, food = D(hh.fact(r, "Поездки: расходы").raw), D(hh.fact(r, "Продукты: расходы").raw)
    assert D(hh.fact(r, "Разница между категориями").raw) == abs(travel - food)
    assert r.view.chart.kind == "compare" and [b.key for b in r.view.chart.bars] == ["travel", "groceries"]
    assert "больше на" in r.summary_lines[0]
    numbers_ok(hh, r)
    for group_by in ("category", "counterparty", "month", "season"):
        g = await hh.run("analyze_spending", group_by=group_by, period="за полгода")
        assert g.status == "ok" and g.view.chart.bars, group_by
        numbers_ok(hh, g)
    top = await hh.run("analyze_spending", period="за полгода")
    total = D(hh.fact(top, "Расходы за период").raw)
    rep = await hh.inner.get_spending_report(*(await _acc_period(hh))[1:], "category")
    assert total > 0 and rep.total > 0


async def test_period_words(h: Harness) -> None:
    from datetime import date

    from apps.agent.tools.money.common import money_period

    ctx = h.ctx()
    cases = {
        "за три месяца": date(2026, 9, 1),
        "за 3 месяца": date(2026, 9, 1),
        "за полгода": date(2026, 6, 1),
        "с лета": date(2026, 6, 1),
        "с весны": date(2026, 3, 1),
        "с зимы": date(2025, 12, 1),
        "с марта": date(2026, 3, 1),
        "с декабря": date(2025, 12, 1),
        "с начала года": date(2026, 1, 1),
        "за октябрь": date(2026, 10, 1),
    }
    for phrase, start in cases.items():
        p = money_period(ctx, phrase, None, None)
        assert p.date_from == start and p.explicit, phrase
    default = money_period(ctx, None, None, None, default_months=6)
    assert default.date_from == date(2026, 6, 1) and default.date_to == date(2026, 11, 25) and not default.explicit


async def test_trends_savings_cards_on_both_banks(hh: Harness) -> None:
    tr = await hh.run("get_spending_trends")
    assert tr.status == "ok" and tr.view.chart.kind == "trend"
    numbers_ok(hh, tr)
    sv = await hh.run("find_savings")
    assert sv.status == "ok" and sv.view.items
    kinds = {i.key for i in sv.view.items}
    assert "missed_cashback" in kinds
    actions = {i.key: i.action_text for i in sv.view.items if i.action_text}
    assert actions["missed_cashback"].startswith("Оформи карту")
    numbers_ok(hh, sv)
    cards = await hh.run("compare_cards")
    assert cards.status == "ok" and len(cards.view.chart.bars) == 4
    assert len(cards.view.items) <= 1, "карточкой — только лучшая карта, остальные — на графике"
    rep = await hh.inner.get_cashback_report(6)
    best = rep.offers[0]
    assert D(hh.fact(cards, f"{best.product.title}: чистая выгода в год").raw) == best.net_year
    assert [b.key for b in cards.view.chart.bars][0] == best.product.id
    assert not cards.view.items or cards.view.items[0].key == best.product.id
    assert sum(1 for i in cards.view.items if i.action_text) <= 1
    numbers_ok(hh, cards)


async def test_savings_do_not_call_business_growth_a_saving(h: Harness) -> None:
    sv = await h.run("find_savings")
    assert not any(line.startswith("Выросли расходы") and "Поставщики" in line for line in sv.summary_lines)


async def test_savings_name_the_main_finding_first_and_explain_each(h: Harness) -> None:
    """Переписка человека 16:00, замечания 3–4: первой строкой — итог своими словами и главная находка; находки по
    убыванию суммы; у каждой одна строка «что это» и действие; оговорка «расчёт, а не совет» — не в «Предположил»."""
    sv = await h.run("find_savings")
    items = sv.view.items
    assert items, "в демо-данных есть находки"
    first = sv.summary_lines[0]
    assert first.startswith("Нашёл, на чём сэкономить"), first
    assert items[0].title_text in first
    assert all(item.note_text for item in items)
    assert all(item.action_label and item.action_text for item in items)
    assert not any("расчёт, а не совет" in a.text for a in sv.assumptions)
    assert "расчёт, а не совет" in (sv.view.note_text or "")


async def test_loan_info(hh: Harness) -> None:
    r = await hh.run("get_loan_info")
    assert r.status == "ok"
    loan = (await hh.inner.list_loans())[0]
    assert D(hh.fact(r, "Остаток основного долга").raw) == loan.balance
    assert D(hh.fact(r, "Осталось выплатить по кредиту").raw) == loan.total_left
    assert hh.fact(r, "Дата ближайшего платежа").raw == loan.next_payment.due.isoformat()
    assert r.view.link_url == "/loans"
    numbers_ok(hh, r)


async def test_loan_info_matches_demo(h: Harness) -> None:
    r = await h.run("get_loan_info")
    text = "\n".join(r.summary_lines)
    assert "15.12.2026" in text and "587,56" in text
    avail = D(h.fact(r, "Доступно").raw)
    income = D(h.fact(r, "Ожидаемые поступления до платежа").raw)
    out = D(h.fact(r, "Счета и обязательные платежи до этой даты").raw)
    left = avail + income - out - D("587.56")
    # «хватает ли» — тем же расчётом, что прогноз на этот день: неоплаченные счета не забыты (проверяющий, п. 42)
    f = await h.run("forecast_balance", until="2026-12-15")
    assert D(h.fact(f, "Останется по прогнозу").raw) == left  # платёж по кредиту прогноз уже вычел (круг 3, А17)
    if left >= 0:
        assert "Денег хватает" in text and D(h.fact(r, "Останется после платежа по кредиту").raw) == left
    else:
        assert "Денег может не хватить" in text and D(h.fact(r, "Не хватает").raw) == -left


# --- черновики ----------------------------------------------------------------------------------------------------
async def test_early_repayment_asks_mode_with_both_calculations(hh: Harness) -> None:
    before = len(await hh.inner.list_documents())
    r = await hh.run("create_loan_repayment", amount="2 000")
    assert r.status == "clarification" and r.document is None
    opts = r.clarification.options
    assert [o.payload["mode"] for o in opts] == ["reduce_payment", "reduce_term"]
    assert "Экономия" in opts[0].label and "Экономия" in opts[1].label
    numbers_ok(hh, r)
    assert len(await hh.inner.list_documents()) == before, "вопрос черновика не создаёт"


async def test_early_repayment_draft_waits_for_human(hh: Harness) -> None:
    before = (await hh.inner.list_loans())[0]
    r = await hh.run("create_loan_repayment", amount="2 000", mode="reduce_term")
    assert r.status == "ok" and r.document is not None
    doc = r.document
    assert doc.type == "loan_repayment" and doc.status.value == "DRAFT" and doc.confirmation == "code"
    assert doc.amount == D("2000.00")
    assert D(hh.fact(r, "Экономия на процентах").raw) == D(doc.details["saved"]) > 0
    assert hh.fact(r, "Последний платёж после").raw == doc.details["last_due_after"]
    after = (await hh.inner.list_loans())[0]
    assert after.balance == before.balance, "черновик долг не меняет"
    numbers_ok(hh, r)


async def test_early_repayment_errors_are_explained(hh: Harness) -> None:
    low = await hh.run("create_loan_repayment", amount="100", mode="reduce_term")
    assert low.status == "error" and "500,00" in low.error.what and low.error.next_text
    big = await hh.run("create_loan_repayment", amount="99 999", mode="reduce_payment")
    assert big.status == "error" and big.document is None
    assert "полностью" in (big.error.next_text or "") or big.error.code == "INSUFFICIENT_FUNDS"


async def test_full_repayment_takes_amount_from_bank(h: Harness) -> None:
    quote = await h.inner.quote_full_repayment("loan_main_1")
    r = await h.run("create_loan_repayment", mode="full", amount="1")
    assert r.status == "ok" and r.document.amount == quote.amount == D("4449.90")
    assert r.document.confirmation == "code"
    numbers_ok(h, r)


async def test_no_amount_asks_amount(hh: Harness) -> None:
    r = await hh.run("create_loan_repayment")
    assert r.status == "clarification" and r.clarification.topic == "amount"
    assert r.clarification.options[0].payload == {"mode": "full"}
    numbers_ok(hh, r)


async def test_order_card(hh: Harness) -> None:
    r = await hh.run("order_card", product="Поездки")
    assert r.status == "ok" and r.document.type == "request"
    assert r.document.details["kind"] == "card_order" and r.document.details["product_id"] == "cardp_trip"
    assert r.document.status.value == "DRAFT"
    numbers_ok(hh, r)
    best = await hh.run("order_card")
    rep = await hh.inner.get_cashback_report(6)
    assert best.document.details["product_id"] == rep.offers[0].product.id
    assert any("самую выгодную" in a.text for a in best.assumptions), "выбор карты сказан как допущение"
    full_name = await hh.run("order_card", product="Бизнес-карта «Обед»")
    assert full_name.document.details["product_id"] == "cardp_lunch", "полное название с кавычками — та же карта"
    unknown = await hh.run("order_card", product="Золотая")
    assert unknown.status == "clarification" and len(unknown.clarification.options) == 4


async def test_change_plan(hh: Harness) -> None:
    ask = await hh.run("change_tariff_plan")
    assert ask.status == "clarification" and len(ask.clarification.options) == 2
    numbers_ok(hh, ask)
    r = await hh.run("change_tariff_plan", plan="Лёгкий")
    assert r.status == "ok" and r.document.details["plan_id"] == "plan_light"
    assert r.document.status.value == "DRAFT"
    same = await hh.run("change_tariff_plan", plan="Старт")
    assert same.status == "clarification", "текущий пакет не «меняется» на себя"


async def test_paid_certificate_shows_price_and_language(hh: Harness) -> None:
    r = await hh.run("create_certificate_request", kind="certificate_balance", language="en")
    assert r.status == "ok" and r.document.confirmation == "code"
    assert D(hh.fact(r, "Плата за справку").raw) == D("5.00")
    text = "\n".join(r.summary_lines)
    assert "5,00" in text and "английском" in text
    free = await hh.run("create_certificate_request", kind="certificate_no_debt")
    assert free.document.confirmation == "button"


@pytest.mark.parametrize("period", ["в ноябре", "в октябре"])
async def test_cashflow_and_spending_report_say_the_same_spent(h: Harness, period: str) -> None:
    """Круг проверяющих 2: «потрачено» в ответе и на главной — одно число, какой бы операцией ни ответили."""
    flow = await h.run("analyze_cashflow", period=period)
    report = await h.run("analyze_spending", period=period)
    one = {D(f.raw) for f in h.facts.facts if f.id in flow.fact_ids and f.label == "Потрачено"}
    head = next(f for f in h.facts.facts if f.id == report.view.headline_fact_id)  # type: ignore[attr-defined]
    assert one == {D(head.raw)}, (one, head.label, head.raw)

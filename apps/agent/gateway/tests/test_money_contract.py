"""Контрактные тесты `BankGatewayMoney` (docs/10): один набор на банк А и на банк в памяти.

Сверяются свойства, а не конкретные цифры: итог равен сумме строк, график кредита сходится с телом,
чужое не видно, а всё, что двигает деньги, — черновик с подтверждением кодом.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from apps.agent.gateway.demo_data import MAIN, SECOND, build_demo_bank
from apps.agent.gateway.money import BankAGatewayMoney, MemoryGatewayMoney, extend_money
from apps.agent.gateway.wave2 import extend_memory_bank
from apps.common.bank import BankError, BankErrorCode, DocStatus, DocumentDraftInput
from apps.common.bank_money import MONEY_READ_METHODS, BankGatewayMoney
from apps.common.clock import FixedClock

pytestmark = pytest.mark.contract
D = Decimal
Z = D("0.00")
NOW = "2026-11-25T10:00:00+03:00"
A, B = date(2026, 9, 1), date(2026, 11, 25)


@dataclass
class MoneyEnv:
    gw: Any
    other: Any
    account: str
    loan: str  # действующий кредит; пусто — банк кредитов не выдаёт
    word: str  # слово, по которому в выписке есть регулярные поступления
    certificate_fee: Decimal = D("5.00")


def memory_env() -> MoneyEnv:
    bank = extend_money(extend_memory_bank(build_demo_bank(FixedClock(NOW))))
    main, second = bank.login(MAIN), bank.login(SECOND)
    return MoneyEnv(MemoryGatewayMoney(bank, main.access_token), MemoryGatewayMoney(bank, second.access_token),
                    "acc_byn", "loan_0001", "Корзинка")  # fmt: skip


def bank_a_env() -> MoneyEnv:
    from apps.mockbank.app import create_app

    return http_env(create_app, BankAGatewayMoney, "loan_main_1", "Evolution")


def bank_b_env() -> MoneyEnv:
    from apps.agent.gateway.bank_b import BankBGateway
    from apps.mockbank_b.app import create_app

    return http_env(create_app, BankBGateway, "", "Седло", D("3.50"))


def http_env(create_app: Any, gateway_cls: Any, loan: str, word: str, fee: Decimal = D("5.00")) -> MoneyEnv:
    from fastapi.testclient import TestClient

    from apps.common.settings import load_settings

    app = create_app(load_settings(), FixedClock(NOW), db_path=":memory:", service_key="k", processing_delay_ms=0)
    service = TestClient(app)
    main = service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    second = service.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    http = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.ASGITransport(app=app))
    return MoneyEnv(gateway_cls(http, main["access_token"], trace_id="tr_money"),
                    gateway_cls(http, second["access_token"], trace_id="tr_money"),
                    "acc_main_byn", loan, word, fee)  # fmt: skip


ENVS = {"bank_a": bank_a_env, "bank_b": bank_b_env, "memory": memory_env}


@pytest.fixture(params=sorted(ENVS))
def env(request: pytest.FixtureRequest) -> MoneyEnv:
    return ENVS[request.param]()


async def expect_error(coro: Any, *codes: BankErrorCode) -> BankError:
    with pytest.raises(BankError) as err:
        await coro
    assert err.value.code in codes, err.value
    return err.value


def test_adapters_implement_money_protocol(env: MoneyEnv) -> None:
    assert isinstance(env.gw, BankGatewayMoney)
    assert all(callable(getattr(env.gw, name)) for name in MONEY_READ_METHODS)
    assert not any("sign" in name or "execute" in name for name in MONEY_READ_METHODS)


async def test_statement_report_totals_equal_rows(env: MoneyEnv) -> None:
    st = await env.gw.get_statement_report(env.account, A, B)
    assert st.count == len(st.transactions) > 0
    assert st.turnover_credit == sum((t.amount for t in st.transactions if t.direction == "credit"), Z)
    assert st.turnover_debit == sum((t.amount for t in st.transactions if t.direction == "debit"), Z)
    assert sum((m.credit for m in st.months), Z) == st.turnover_credit
    assert sum((m.debit for m in st.months), Z) == st.turnover_debit
    assert all(A <= t.booked_at.date() <= B for t in st.transactions)
    assert all(t.spending for t in st.transactions), "у каждой строки есть категория — хотя бы «без категории»"


async def test_statement_word_filter(env: MoneyEnv) -> None:
    full = await env.gw.get_statement_report(env.account, A, B)
    part = await env.gw.get_statement_report(env.account, A, B, word=env.word)
    assert 0 < part.count < full.count and part.filter.word == env.word
    assert all(env.word.lower() in f"{t.counterparty_name} {t.purpose}".lower() for t in part.transactions)
    assert part.closing_balance == full.closing_balance, "остатки — по всему счёту, отбор их не меняет"
    credit = await env.gw.get_statement_report(env.account, A, B, direction="credit", amount_min=D("100"))
    assert all(t.direction == "credit" and t.amount >= D("100") for t in credit.transactions)
    empty = await env.gw.get_statement_report(env.account, A, B, word="Несуществующий")
    assert empty.count == 0 and empty.turnover_credit == Z and len(empty.months_without_credit) == 3


async def test_foreign_data_is_not_visible(env: MoneyEnv) -> None:
    await expect_error(env.other.get_statement_report(env.account, A, B), BankErrorCode.NOT_FOUND,
                       BankErrorCode.ACCESS_DENIED)  # fmt: skip
    loan = env.loan or "loan_none"
    await expect_error(env.other.preview_early_repayment(loan, D("2000"), "reduce_term"), BankErrorCode.NOT_FOUND)
    await expect_error(env.other.quote_full_repayment(loan), BankErrorCode.NOT_FOUND)
    assert await env.other.list_loans() == []
    draft = DocumentDraftInput(type="loan_repayment", amount=D("2000.00"),
                               details={"loan_id": loan, "mode": "reduce_term"})  # fmt: skip
    await expect_error(env.other.create_document(draft, idempotency_key="k-foreign-loan"), BankErrorCode.NOT_FOUND)


async def test_spending_report_adds_up(env: MoneyEnv) -> None:
    for group_by in ("category", "counterparty", "month", "season"):
        sp = await env.gw.get_spending_report(A, B, group_by)
        assert sp.groups and sum((g.amount for g in sp.groups), Z) == sp.total, group_by
        assert sum(g.count for g in sp.groups) == sp.count
        amounts = [g.amount for g in sp.groups]
        assert group_by in ("month", "season") or amounts == sorted(amounts, reverse=True)
    cats = {g.key for g in (await env.gw.get_spending_report(A, B, "category")).groups}
    assert {"groceries", "fuel", "cafe"} <= cats and "transfer" not in cats and "income" not in cats
    await expect_error(env.gw.get_spending_report(B, A, "category"), BankErrorCode.INVALID_REQUISITES)


async def test_trends_and_monthly(env: MoneyEnv) -> None:
    tr = await env.gw.get_spending_trends()
    assert tr.month == "2026-10" and tr.trends
    assert all(t.diff == t.current - t.usual for t in tr.trends)
    mo = await env.gw.get_monthly_flows(date(2026, 6, 1), B)
    assert [m.month for m in mo.months] == ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    assert all(sum(m.by_category.values(), Z) == m.expenses for m in mo.months)


async def test_loan_schedule_and_previews(env: MoneyEnv) -> None:
    loans = await env.gw.list_loans()
    if not env.loan:
        # банк кредитов не выдаёт: список пуст, а документ на погашение банк не примет
        assert loans == []
        err = await expect_error(
            env.gw.create_document(
                DocumentDraftInput(type="loan_repayment", amount=D("2000.00"),
                                   details={"loan_id": "loan_x", "mode": "reduce_term"}),
                idempotency_key="k-no-loans",
            ),
            BankErrorCode.NOT_FOUND,
        )  # fmt: skip
        assert err.details["reason"] == "not_in_bank" and err.details["feature"] == "credits"
        return
    assert [x.id for x in loans] == [env.loan]
    loan = loans[0]
    assert sum((p.principal for p in loan.schedule), Z) == loan.principal
    left = [p for p in loan.schedule if not p.paid]
    assert len(left) == loan.payments_left > 0 and loan.next_payment == left[0]
    assert loan.balance == sum((p.principal for p in left), Z)
    assert loan.total_left == loan.balance + loan.interest_left
    pay = await env.gw.preview_early_repayment(env.loan, D("2000"), "reduce_payment")
    term = await env.gw.preview_early_repayment(env.loan, D("2000"), "reduce_term")
    assert pay.payment_after < pay.payment_before and pay.last_due_after == pay.last_due_before
    assert term.last_due_after < term.last_due_before and term.payment_after == term.payment_before
    assert term.saved > pay.saved > 0
    quote = await env.gw.quote_full_repayment(env.loan)
    assert quote.amount == quote.balance + quote.interest and quote.balance == loan.balance
    low = await expect_error(env.gw.preview_early_repayment(env.loan, D("100"), "reduce_term"),
                             BankErrorCode.INVALID_REQUISITES)  # fmt: skip
    assert low.details["reason"] == "below_minimum"
    big = await expect_error(env.gw.preview_early_repayment(env.loan, D("99999"), "reduce_term"),
                             BankErrorCode.INVALID_REQUISITES)  # fmt: skip
    assert big.details["reason"] == "above_balance"


@pytest.mark.security
async def test_loan_repayment_is_a_draft_signed_by_code(env: MoneyEnv) -> None:
    if not env.loan:
        assert await env.gw.list_loans() == []  # кредитов в этом банке нет: погашать нечего
        return
    before = (await env.gw.list_loans())[0]
    draft = DocumentDraftInput(type="loan_repayment", amount=D("2000.00"),
                               details={"loan_id": env.loan, "mode": "reduce_term"})  # fmt: skip
    doc = await env.gw.create_document(draft, idempotency_key="k-loan-1")
    assert doc.status == DocStatus.DRAFT and doc.confirmation == "code" and doc.amount == D("2000.00")
    assert D(doc.details["saved"]) > 0 and doc.details["last_due_after"] < doc.details["last_due_before"]
    again = await env.gw.create_document(draft, idempotency_key="k-loan-1")
    assert again.id == doc.id, "тот же ключ — тот же черновик"
    after = (await env.gw.list_loans())[0]
    assert after.balance == before.balance, "черновик долг не меняет"
    full = await env.gw.create_document(
        DocumentDraftInput(type="loan_repayment", details={"loan_id": env.loan, "mode": "full"}),
        idempotency_key="k-loan-full",
    )
    quote = await env.gw.quote_full_repayment(env.loan)
    assert full.amount == quote.amount and full.confirmation == "code"


async def test_cards_plans_and_savings(env: MoneyEnv) -> None:
    products = await env.gw.list_card_products()
    assert len(products) == 4 and all(p.id.startswith("cardp_") for p in products)
    rep = await env.gw.get_cashback_report(6)
    assert rep.purchases_count > 0 and len(rep.offers) == len(products)
    nets = [o.net_year for o in rep.offers]
    assert nets == sorted(nets, reverse=True)
    for o in rep.offers:
        assert o.net == o.cashback - o.fee and o.cashback <= o.gross
        assert sum((line.spend for line in o.lines), Z) == rep.purchases_total
    plans = await env.gw.list_tariff_plans()
    assert sum(1 for p in plans if p.current) == 1
    savings = await env.gw.get_savings_report()
    assert savings.findings and all(f.amount_year > 0 for f in savings.findings)
    card = next(f for f in savings.findings if f.kind == "missed_cashback")
    assert card.action == "order_card" and card.action_ref == rep.offers[0].product.id


async def test_requests_card_plan_certificate(env: MoneyEnv) -> None:
    best = (await env.gw.get_cashback_report(6)).offers[0].product
    card = await env.gw.create_document(
        DocumentDraftInput(type="request", details={"kind": "card_order", "product_id": best.id}),
        idempotency_key="k-card-1",
    )
    assert card.status == DocStatus.DRAFT and card.details["title"] == best.title
    await expect_error(
        env.gw.create_document(
            DocumentDraftInput(type="request", details={"kind": "card_order", "product_id": "cardp_none"}),
            idempotency_key="k-card-2",
        ),
        BankErrorCode.NOT_FOUND,
    )
    plans = await env.gw.list_tariff_plans()
    current = next(p for p in plans if p.current)
    other = next(p for p in plans if not p.current)
    await expect_error(
        env.gw.create_document(
            DocumentDraftInput(type="request", details={"kind": "tariff_change", "plan_id": current.id}),
            idempotency_key="k-plan-1",
        ),
        BankErrorCode.INVALID_REQUISITES,
    )
    plan = await env.gw.create_document(
        DocumentDraftInput(type="request", details={"kind": "tariff_change", "plan_id": other.id}),
        idempotency_key="k-plan-2",
    )
    assert plan.details["title"] == other.title
    cert = await env.gw.create_document(
        DocumentDraftInput(type="request", details={"kind": "certificate_balance", "language": "en"}),
        idempotency_key="k-cert-1",
    )
    assert cert.confirmation == "code" and cert.fee == env.certificate_fee, "платная справка подтверждается кодом"
    assert cert.details["language"] == "en" and cert.details["fee"] == f"{env.certificate_fee:.2f}"

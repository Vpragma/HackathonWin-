"""Контракт `BankGatewayWave2`: одиннадцать методов чтения одинаково ведут себя у банка в памяти и у банка А."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from apps.agent.gateway.wave2.tests.conftest import Env
from apps.common.bank import BankError, BankErrorCode, DocumentDraftInput
from apps.common.bank_wave2 import (
    TRANSACTION_CATEGORIES,
    WAVE2_READ_METHODS,
    AcquiringSummary,
    BankGatewayWave2,
    Card,
    CreditOffer,
    DepositOffer,
    Employee,
    PaymentSchedule,
    PaymentTemplate,
    Statement,
)

pytestmark = pytest.mark.contract


async def test_implements_protocol(env: Env) -> None:
    assert isinstance(env.gw, BankGatewayWave2)
    for name in WAVE2_READ_METHODS:
        assert callable(getattr(env.gw, name)), name


async def test_lists_are_contract_models(env: Env) -> None:
    cards = await env.gw.list_cards()
    assert cards and all(isinstance(c, Card) for c in cards)
    assert all(c.masked_number.startswith("**** ") and len(c.masked_number) == 9 for c in cards)
    emps = await env.gw.list_employees()
    assert len(emps) >= 2 and all(isinstance(e, Employee) and e.salary > 0 for e in emps)
    tpls = await env.gw.list_templates()
    assert tpls and all(isinstance(t, PaymentTemplate) for t in tpls)
    sch = await env.gw.list_schedules(status="active")
    assert sch and all(isinstance(s, PaymentSchedule) and s.status == "active" for s in sch)
    assert all(s.rule.kind == "monthly" and s.next_date and s.next_date > env.today for s in sch)
    offers = await env.gw.list_deposit_offers()
    credit = await env.gw.list_credit_offers()
    if env.name == "bank_b":
        assert offers == [] and credit == []  # депозитов и кредитов в этом банке нет: списки пусты, а не выдуманы
    else:
        assert offers and all(isinstance(o, DepositOffer) and o.term_days > 0 for o in offers)
        assert {c.kind for c in credit} == {"overdraft", "credit"} and all(isinstance(c, CreditOffer) for c in credit)
    assert isinstance(await env.gw.list_deposits(), list)


async def test_money_fields_are_decimal(env: Env) -> None:
    for card in await env.gw.list_cards():
        assert card.daily_limit is None or isinstance(card.daily_limit, Decimal)
    for offer in await env.gw.list_credit_offers():
        assert isinstance(offer.limit, Decimal) and isinstance(offer.rate_percent, Decimal)


async def test_acquiring_summary_adds_up(env: Env) -> None:
    s = await env.gw.get_acquiring_summary(env.today - timedelta(days=14), env.today)
    assert isinstance(s, AcquiringSummary)
    assert s.count > 0 and s.total > 0 and s.total - s.fee_total == s.net_total
    assert sum((t.total for t in s.terminals), Decimal("0")) == s.total
    empty = await env.gw.get_acquiring_summary(env.today + timedelta(days=1), env.today + timedelta(days=2))
    assert empty.count == 0 and empty.total == 0


async def test_statement_balances(env: Env) -> None:
    st = await env.gw.get_statement(env.account_id, env.today - timedelta(days=30), env.today)
    assert isinstance(st, Statement) and st.account_id == env.account_id
    assert st.closing_balance == st.opening_balance - st.turnover_debit + st.turnover_credit
    bal = await env.gw.get_balance(env.account_id)
    assert st.closing_balance == bal.balance
    assert sum((t.amount for t in st.transactions if t.direction == "debit"), Decimal("0")) == st.turnover_debit


async def test_transactions_by_category(env: Env) -> None:
    all_rows = await env.gw.list_transactions(env.account_id, env.today - timedelta(days=60), env.today)
    categories = {t.category for t in all_rows if t.category}
    assert categories, "у операций нет категорий"
    cat = sorted(categories)[0]
    rows = await env.gw.list_transactions_by_category(env.account_id, env.today - timedelta(days=60), env.today, cat)
    assert rows and {t.category for t in rows} == {cat}
    if env.name == "bank_a":
        assert categories <= set(TRANSACTION_CATEGORIES)


async def test_documents_by_type(env: Env) -> None:
    draft = DocumentDraftInput(type="request", details={"kind": "operator", "comment": "Позовите человека"})
    doc = await env.gw.create_document(draft, idempotency_key=f"w2-{env.name}-req")
    rows = await env.gw.list_documents_by_type("request")
    assert doc.id in {d.id for d in rows} and {d.type for d in rows} == {"request"}
    assert await env.gw.list_documents_by_type("payment_batch") == []


@pytest.mark.security
async def test_second_client_sees_nothing_of_main(env: Env) -> None:
    main_cards = {c.id for c in await env.gw.list_cards()}
    other_cards = {c.id for c in await env.gw_other.list_cards()}
    assert main_cards.isdisjoint(other_cards)
    for name in ("list_employees", "list_templates", "list_schedules", "list_deposits", "list_credit_offers"):
        assert await getattr(env.gw_other, name)() == [], name
    with pytest.raises(BankError) as exc:
        await env.gw_other.get_statement(env.account_id, env.today - timedelta(days=7), env.today)
    assert exc.value.code is BankErrorCode.NOT_FOUND
    with pytest.raises(BankError) as exc:
        await env.gw_other.list_transactions_by_category(env.account_id, env.today, env.today, "rent")
    assert exc.value.code is BankErrorCode.NOT_FOUND
    s = await env.gw_other.get_acquiring_summary(env.today - timedelta(days=14), env.today)
    assert s.count == 0

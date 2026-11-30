"""Готовые учебные клиенты (17.3): у каждого своё дело и свои данные, деньги сходятся, клиенты показа не изменились."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from apps.mockbank import requisites as rq
from apps.mockbank import seed_b, seed_ready
from apps.mockbank.seed import Client, SeedData, generate
from apps.mockbank.tests.conftest import Bank

D = Decimal
T = date(2026, 11, 25)
DAYS = [
    T,
    date(2026, 11, 28),
    date(2026, 11, 30),
    date(2026, 12, 1),
    date(2026, 12, 3),
    date(2026, 12, 5),
    date(2027, 1, 1),
    date(2027, 3, 15),
]
TARGETS = {
    None: {
        "acc_coffee_byn": seed_ready.COFFEE_BYN,
        "acc_cargo_byn": seed_ready.CARGO_BYN,
        "acc_cargo_eur": seed_ready.CARGO_EUR,
        "acc_main_byn": D("4870.40"),
    },
    "b": {"acc_main_byn": seed_b.TARGET_MAIN_BYN, "acc_second_byn": seed_b.TARGET_SECOND_BYN},
}


def data(variant: str | None, day: date = T) -> SeedData:
    return generate(day, variant=variant)


def ready(variant: str | None, day: date = T) -> list[Client]:
    """Клиенты со своим делом: второй учебный ИП (`second`) нужен проверкам «чужое не видно», данных у него немного."""
    return [c for c in data(variant, day).clients if c.profile != "second"]


def test_every_ready_client_has_a_name_and_a_business_of_his_own() -> None:
    a, b = ready(None), ready("b")
    assert [c.profile for c in a] == ["main", "coffee", "cargo"] and [c.profile for c in b] == ["main"]
    assert [c.about for c in a] == [
        "Изготовление корпусной мебели на заказ, Минск",
        "Кофейня, Брест",
        "Грузоперевозки, Могилёв",
    ]
    assert b[0].about == "Ветеринарный кабинет, Гродно"
    everyone = [*data(None).clients, *data("b").clients]
    assert all(c.about and c.display_name.startswith("ИП ") for c in everyone)
    assert len({c.display_name for c in everyone}) == len({c.unp for c in everyone}) == len(everyone)


def test_every_ready_client_can_log_in(bank: Bank) -> None:
    for c in ready(None):
        client, tokens, _ = bank.core.login(c.profile)
        assert client.display_name == c.display_name and set(tokens) == {"access", "sign", "phone"}
        accounts = bank.http.get("/v1/accounts", headers={"Authorization": f"Bearer {tokens['access']}"}).json()[
            "items"
        ]
        assert accounts and all(a["id"].startswith(f"acc_{c.profile}_") for a in accounts)


@pytest.mark.parametrize("variant", [None, "b"])
@pytest.mark.parametrize("day", DAYS)
def test_money_adds_up_on_any_day(variant: str | None, day: date) -> None:
    """Остаток = начальный + операции, остаток после каждой строки сходится и нигде не уходит в минус."""
    d = data(variant, day)
    for acc_id, target in TARGETS[variant].items():
        assert d.balance(acc_id) == target, acc_id
    for acc in d.accounts:
        running = acc.opening_balance
        assert running >= 0, acc.id
        for tr in sorted((t for t in d.transactions if t.account_id == acc.id), key=lambda t: (t.booked_at, t.id)):
            assert tr.booked_at.date() < day and tr.amount > 0
            running += tr.amount if tr.direction == "credit" else -tr.amount
            assert tr.balance_after == running and running >= 0, (acc.id, tr.id)
        assert d.balance(acc.id) == running


@pytest.mark.parametrize("variant", [None, "b"])
def test_documents_fees_invoices_and_taxes_agree(variant: str | None) -> None:
    d = data(variant)
    docs = {x.id: x for x in d.documents}
    by_doc: dict[str, list] = {}
    for tr in d.transactions:
        if tr.document_id:
            by_doc.setdefault(tr.document_id, []).append(tr)
    for doc in d.documents:
        rows = by_doc.get(doc.id, [])
        if doc.status != "EXECUTED":
            assert rows == [] and doc.executed_at is None
            continue
        fees = sum((t.amount for t in rows if t.category == "bank_fee"), D("0"))
        moved = sum((t.amount for t in rows if t.category != "bank_fee" and t.direction == "debit"), D("0"))
        assert fees == doc.fee and moved == doc.amount, doc.id
        assert all(f"№ {doc.number}" in t.purpose for t in rows if t.category == "bank_fee")
    for inv in d.invoices:
        assert sum((i.sum for i in inv.items), D("0")) == inv.amount
        paid = sum((docs[i].amount for i in inv.payment_document_ids), D("0"))
        assert inv.direction == "outgoing" or paid == inv.paid_amount, inv.number
    for obl in d.obligations:
        assert obl.status in ("paid", "upcoming"), (obl.id, obl.status)
        if obl.status == "paid":
            assert docs[obl.paid_document_id].amount == obl.amount
    for s in d.settlements:
        assert s.gross - s.fee == s.net
        assert next(t for t in d.transactions if t.id == s.transaction_id).amount == s.net


@pytest.mark.parametrize("variant", [None, "b"])
@pytest.mark.parametrize("day", DAYS)
def test_calendar_and_unpaid_invoices_for_every_ready_client(variant: str | None, day: date) -> None:
    d = data(variant, day)
    for cl in ready(variant, day):
        upcoming = [o.subkind for o in d.obligations if o.client_id == cl.id and o.status == "upcoming"]
        assert sorted(upcoming) == ["fszn_employees", "income_tax", "income_tax_agent"], (cl.profile, upcoming)
        unpaid = [i for i in d.invoices if i.client_id == cl.id and i.status == "unpaid"]
        assert len([i for i in unpaid if i.direction == "incoming"]) >= 3
        assert len([i for i in unpaid if i.direction == "outgoing"]) >= 2
        assert [x for x in d.cards if x.client_id == cl.id]
        assert [x for x in d.employees if x.client_id == cl.id and x.last_paid_at]
        months = {t.booked_at.strftime("%Y-%m") for t in d.transactions if t.account_id == f"acc_{cl.profile}_byn"}
        assert len(months) >= 6, "история — за несколько месяцев"


@pytest.mark.parametrize("variant", [None, "b"])
def test_requisites_are_valid_and_fictional(variant: str | None) -> None:
    d = data(variant)
    for unp in [c.unp for c in d.clients] + [c.unp for c in d.counterparties]:
        assert rq.validate_unp(unp) is None and unp.startswith(rq.FICTIONAL_UNP_PREFIX)
    ibans = [a.iban for a in d.accounts] + [c.iban for c in d.counterparties] + [e.card_iban for e in d.employees]
    for iban in ibans:
        assert rq.validate_iban(iban) is None and iban[4] == rq.FICTIONAL_BANK_PREFIX
    assert len({a.iban for a in d.accounts}) == len(d.accounts)
    known = {b.bic for b in d.banks}
    assert all(c.bic in known and rq.validate_iban_matches_bic(c.iban, c.bic) is None for c in d.counterparties)


def test_clients_share_nothing() -> None:
    """Дела разные: ни получателей, ни счетов, ни имён общих — ни между клиентами, ни между банками."""
    a, b = data(None), data("b")
    people: dict[str, set[str]] = {}
    for d, bank_key in ((a, "a"), (b, "b")):
        for c in d.clients:
            names = {x.name for x in d.counterparties if x.client_id == c.id}
            ibans = {x.iban for x in d.counterparties if x.client_id == c.id}
            people[f"{bank_key}:{c.profile}"] = names | ibans | {c.unp, c.full_name}
    keys = sorted(people)
    for i, one in enumerate(keys):
        for two in keys[i + 1 :]:
            assert not people[one] & people[two], (one, two)


def test_demo_client_is_untouched_by_ready_clients() -> None:
    """Корпус и сценарии считают по клиенту показа: его строк новые клиенты не сдвинули."""
    d = data(None)
    main = next(c for c in d.clients if c.profile == "main")
    assert main.full_name.endswith("Кравченко Ольга Николаевна") and main.unp == rq.next_unp("99100001")
    assert len([x for x in d.counterparties if x.client_id == main.id]) == 20
    kov = next(c for c in d.counterparties if c.id == "cp_kovalev")
    assert kov.unp == rq.next_unp("99300002") and kov.iban.endswith("0000000000000005")
    assert d.balance("acc_main_byn") == D("4870.40") and d.balance("acc_second_byn") == D("2315.60")

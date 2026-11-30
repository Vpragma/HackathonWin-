"""Антимошенник по пакету: судим по самому опасному получателю и самому крупному платежу, а не по пакету целиком."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from apps.agent.policy import fraud_batch
from apps.common.bank import BankError, BankErrorCode, Counterparty, Document

D = Decimal


def cp(cp_id: str, *, new: bool = False, kind: str = "legal", paid: int = 5) -> Counterparty:
    return Counterparty(id=cp_id, name=cp_id, iban="BY44XUCB30130000000200010001", bic="XUCBBY2X", bank_name="Банк",
                        kind=kind, is_new=new, payments_count=paid)  # fmt: skip


def batch(*items: tuple[str, str]) -> Document:
    return Document(
        id="doc_1", number="1", type="payment_batch", status="DRAFT", fingerprint="fp",
        created_at=datetime(2026, 11, 25, 10, 0), amount=sum((D(a) for _, a in items), D("0.00")),
        details={"items": [{"counterparty_id": c, "amount": a, "purpose": "Оплата"} for c, a in items]},
    )  # fmt: skip


class Gw:
    """Банк для теста: справочник и чтение по одному."""

    def __init__(self, book: list[Counterparty], rest: list[Counterparty] | None = None, down: bool = False) -> None:
        self.book, self.rest, self.down = book, {c.id: c for c in rest or []}, down
        self.read: list[str] = []

    async def directory(self) -> list[Counterparty]:
        if self.down:
            raise BankError(BankErrorCode.BANK_UNAVAILABLE)
        return self.book

    async def get_counterparty(self, cp_id: str) -> Counterparty:
        self.read.append(cp_id)
        if cp_id not in self.rest:
            raise BankError(BankErrorCode.NOT_FOUND)
        return self.rest[cp_id]


def ctx(gw: Gw) -> SimpleNamespace:
    return SimpleNamespace(gw=gw)


async def test_known_payees_give_the_least_known_one_and_the_largest_payment() -> None:
    gw = Gw([cp("a", paid=12), cp("b", paid=2), cp("c", paid=40)])
    worst, amount = await fraud_batch.worst(ctx(gw), batch(("a", "10.00"), ("b", "500.50"), ("c", "70.00")))
    assert worst is not None and worst.id == "b" and amount == D("500.50")


@pytest.mark.security
@pytest.mark.parametrize("place", [0, 1, 2])
async def test_new_payee_is_found_anywhere_in_the_batch(place: int) -> None:
    rows = [("a", "10.00"), ("b", "20.00")]
    rows.insert(place, ("stranger", "5.00"))
    gw = Gw([cp("a"), cp("b"), cp("stranger", new=True, paid=0)])
    worst, amount = await fraud_batch.worst(ctx(gw), batch(*rows))
    assert worst is not None and worst.id == "stranger" and amount == D("20.00")


@pytest.mark.security
async def test_new_person_is_more_dangerous_than_a_new_firm() -> None:
    gw = Gw([cp("firm", new=True, paid=0), cp("person", new=True, paid=0, kind="person"), cp("old", kind="person")])
    worst, _ = await fraud_batch.worst(ctx(gw), batch(("firm", "1"), ("person", "1"), ("old", "900")))
    assert worst is not None and worst.id == "person"


async def test_budget_without_history_is_not_a_stranger() -> None:
    gw = Gw([cp("tax", kind="budget", paid=0), cp("shop", paid=1)])
    worst, _ = await fraud_batch.worst(ctx(gw), batch(("tax", "100"), ("shop", "100")))
    assert worst is not None and worst.is_new is False


@pytest.mark.security
@pytest.mark.parametrize(
    "broken",
    [
        {"items": []},
        {},
        {"items": [{"amount": "10.00"}]},
        {"items": [{"counterparty_id": "a", "amount": "десять"}]},
        {"items": [{"counterparty_id": "a"}]},
    ],
)
async def test_unreadable_batch_is_judged_as_before_and_not_milder(broken: dict) -> None:
    """Получателей не прочитать — пакет проверяется по всей сумме и без поблажки «знакомый получатель»."""
    doc = batch(("a", "700.00"))
    doc.details = broken
    worst, amount = await fraud_batch.worst(ctx(Gw([cp("a")])), doc)
    assert worst is None and amount == D("700.00")


@pytest.mark.security
async def test_bank_outage_or_unknown_payee_is_not_a_reason_to_calm_down() -> None:
    doc = batch(("a", "700.00"), ("ghost", "1.00"))
    for gw in (Gw([], down=True), Gw([cp("a")])):
        worst, amount = await fraud_batch.worst(ctx(gw), doc)
        assert worst is None and amount == D("701.00")


async def test_payees_outside_the_directory_are_read_one_by_one() -> None:
    gw = Gw([cp("a")], rest=[cp("far", new=True, paid=0)])
    worst, _ = await fraud_batch.worst(ctx(gw), batch(("a", "1"), ("far", "1"), ("far", "2")))
    assert worst is not None and worst.id == "far" and gw.read == ["far"]


async def test_too_many_unknown_payees_stop_the_reading() -> None:
    rest = [cp(f"p{i}") for i in range(60)]
    gw = Gw([], rest=rest)
    worst, amount = await fraud_batch.worst(ctx(gw), batch(*((c.id, "1.00") for c in rest)))
    assert len(gw.read) == fraud_batch.LOOK_UPS and worst is None and amount == D("60.00")

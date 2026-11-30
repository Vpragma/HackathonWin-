"""Выписка и список операций отбирают одинаково (проверяющие, А6 и А7): по словам и формам, сумме, получателю."""

from __future__ import annotations

from decimal import Decimal

import pytest

ACC = "acc_main_byn"
PERIOD = {"date_from": "2026-08-01", "date_to": "2026-11-25"}


def ids(bank, who, path: str, key: str, **params) -> list[str]:
    r = bank.http.get(path, params={**PERIOD, **params}, headers=who.a)
    assert r.status_code == 200, r.text
    return sorted(x["id"] for x in r.json()[key])


def both(bank, who, **params) -> tuple[list[str], list[str]]:
    listed = ids(bank, who, f"/v1/accounts/{ACC}/transactions", "items", limit=1000, **params)
    report = ids(bank, who, f"/v1/accounts/{ACC}/statement-report", "transactions", **params)
    return listed, report


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "аренда"},
        {"q": "оплата за аренду"},
        {"q": "личные траты"},
        {"q": "Столовая"},
        {"direction": "debit"},
        {"direction": "credit"},
        {"amount_min": "800.00", "amount_max": "800.00"},
        {"q": "аренда", "direction": "debit", "amount_min": "800.00", "amount_max": "800.00"},
    ],
)
def test_statement_and_list_pick_the_same_rows(bank, params) -> None:
    who = bank.login()
    listed, report = both(bank, who, **params)
    assert listed == report


def test_phrase_finds_the_same_as_the_word(bank) -> None:
    """Снимки 13–14: «аренда» — три операции, «оплата за аренду» — было ноль."""
    who = bank.login()
    word, _ = both(bank, who, q="аренда")
    phrase, _ = both(bank, who, q="оплата за аренду")
    assert word and word == phrase


def test_personal_spending_means_transfers_to_the_personal_card(bank) -> None:
    """Снимок 15: «личные траты» — переводы на личную карту, а не буквальное слово «личные»."""
    who = bank.login()
    r = bank.http.get(
        f"/v1/accounts/{ACC}/statement-report", params={**PERIOD, "q": "личные траты"}, headers=who.a
    ).json()
    assert r["count"] > 0
    assert all("личн" in f"{x['counterparty_name']} {x['purpose']}".lower() for x in r["transactions"])


def test_payee_filter_is_by_record_and_totals_follow(bank) -> None:
    who = bank.login()
    rows = bank.http.get(f"/v1/accounts/{ACC}/transactions", params={**PERIOD, "limit": 1000}, headers=who.a).json()
    payee = next(x["counterparty_id"] for x in rows["items"] if x.get("counterparty_id"))
    mine = [x for x in rows["items"] if x.get("counterparty_id") == payee]
    r = bank.http.get(
        f"/v1/accounts/{ACC}/statement-report", params={**PERIOD, "counterparty_id": payee}, headers=who.a
    ).json()
    assert r["count"] == len(mine) == len(r["transactions"])
    debit = sum((Decimal(x["amount"]) for x in mine if x["direction"] == "debit"), Decimal("0"))
    assert Decimal(r["turnover_debit"]) == debit
    other = bank.login("second")
    foreign = bank.http.get(
        f"/v1/accounts/{ACC}/statement-report", params={**PERIOD, "counterparty_id": payee}, headers=other.a
    )
    assert foreign.status_code == 404

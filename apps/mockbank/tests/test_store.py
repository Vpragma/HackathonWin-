"""Хранилище и сброс: SQLite в файле, деньги целыми копейками, перезапуск поднимает то же состояние."""

from __future__ import annotations

import json

from apps.common import crypto
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from apps.common.bank import PaymentDraftInput
from apps.common.clock import FixedClock
from apps.mockbank.core import BankCore
from apps.mockbank.reset import DB_NAME, reset
from apps.mockbank.seed import generate
from apps.mockbank.store import Store

T = date(2026, 11, 25)


def test_reset_function_builds_file(tmp_path: Path) -> None:
    out = reset(tmp_path, T)
    assert "25.11.2026" in out and (tmp_path / DB_NAME).is_file()
    store = Store(tmp_path / DB_NAME)
    try:
        assert store.is_ready() and store.meta()["today"] == "2026-11-25"
    finally:
        store.close()


def test_money_is_stored_as_integer_kopecks(tmp_path: Path) -> None:
    reset(tmp_path, T)
    conn = sqlite3.connect(tmp_path / DB_NAME)
    try:
        row = conn.execute("SELECT data FROM objects WHERE kind = 'accounts' AND id = 'acc_main_byn'").fetchone()
        tx = conn.execute("SELECT data FROM objects WHERE kind = 'transactions' LIMIT 1").fetchone()
    finally:
        conn.close()
    acc = json.loads(crypto.box().open(row[0]))  # объекты банка зашифрованы при хранении
    assert isinstance(acc["opening_balance"], int)
    assert isinstance(json.loads(crypto.box().open(tx[0]))["amount"], int)


def test_reopen_restores_same_state_and_new_documents(tmp_path: Path) -> None:
    clock = FixedClock("2026-11-25T10:00:00+03:00")
    db = tmp_path / DB_NAME
    store = Store(db)
    core = BankCore(store, clock)
    core.open()  # файла нет — строит исходные данные
    byn = next(a for a in core.data.accounts if a.id == "acc_main_byn")
    assert core.booked(byn) == Decimal("4870.40")
    draft = PaymentDraftInput(from_account_id="acc_main_byn", counterparty_id="cp_kovalev", amount="800.00",
                              purpose="Аренда за декабрь")  # fmt: skip
    doc = core.create_draft("cl_main", draft, channel="web", idempotency_key="k1", trace_id="tr-1", fault_client=None)
    store.close()

    store2 = Store(db)
    core2 = BankCore(store2, clock)
    core2.open()
    try:
        again = next(d for d in core2.data.documents if d.id == doc.id)
        assert again.amount == Decimal("800.00") and again.trace_id == "tr-1"
        assert core2.fingerprint(again) == core.fingerprint(doc)
        assert core2.booked(next(a for a in core2.data.accounts if a.id == "acc_main_byn")) == Decimal("4870.40")
        assert core2.data.labels == core.data.labels
        assert len(core2.data.transactions) == len(core.data.transactions)
    finally:
        store2.close()


def test_reset_on_other_day_shifts_dates() -> None:
    a, b = generate(T), generate(T + timedelta(days=7))
    for label in ("@tx_45", "@doc_rejected", "@doc_draft1"):
        kind = "transactions" if label.startswith("@tx") else "documents"
        oa, ob = a.by_id(kind, a.label(label)), b.by_id(kind, b.label(label))
        da = oa.booked_at.date() if kind == "transactions" else oa.created_at.date()
        db = ob.booked_at.date() if kind == "transactions" else ob.created_at.date()
        assert db - da == timedelta(days=7), label
    inv_a, inv_b = a.by_id("invoices", a.label("@inv_418")), b.by_id("invoices", b.label("@inv_418"))
    assert inv_b.due_date - inv_a.due_date == timedelta(days=7)
    assert a.balance("acc_main_byn") == b.balance("acc_main_byn") == Decimal("4870.40")

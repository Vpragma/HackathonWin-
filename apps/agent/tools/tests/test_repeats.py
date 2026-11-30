"""Двойная оплата (apps/agent/tools/repeats.py): что считается повтором, а что нет. Чистая функция, без банка."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from apps.agent.tools import repeats
from apps.common.bank import DocStatus

TODAY = date(2026, 11, 30)
SUM = Decimal("800.00")


def tx(day: str, purpose: str = "Аренда", amount: str = "800.00", cp: str = "cp_1", doc: str | None = None, **over):
    when = datetime.fromisoformat(day).replace(tzinfo=UTC)
    row = {"counterparty_id": cp, "direction": "debit", "category": "rent", "amount": Decimal(amount),
           "booked_at": when, "purpose": purpose, "document_id": doc}  # fmt: skip
    return NS(**{**row, **over})


def doc(number: str, status: DocStatus, day: str = "2026-11-30", amount: str = "800.00", cp: str = "cp_1"):
    return NS(id=f"doc_{number}", number=number, status=status, payee=NS(id=cp), amount=Decimal(amount),
              created_at=datetime.fromisoformat(day).replace(tzinfo=UTC))  # fmt: skip


def look(history=(), docs=(), purpose="Оплата за аренду", today=TODAY, **over):
    args = {"cp_id": "cp_1", "amount": SUM, "today": today, "days": 30, "purpose": purpose, **over}
    return repeats.look(list(history), list(docs), **args)


MONTHLY = [tx("2026-09-04"), tx("2026-10-05"), tx("2026-11-04")]


def test_second_time_in_the_month_is_noticed_for_a_monthly_payment():
    past = look(MONTHLY)
    assert past.regular and past.kind == "month" and past.month[-1][0] == date(2026, 11, 4)
    assert look(MONTHLY, today=date(2026, 12, 4)).kind == ""  # следующий месяц — обычный платёж
    assert look(MONTHLY, today=date(2026, 11, 6)).kind == "recent"  # через два дня — похоже на повтор и так


def test_same_period_in_the_purpose_is_noticed_whatever_the_date():
    past = look([tx("2026-10-28", "Аренда за ноябрь 2026")], purpose="Аренда за ноябрь 2026", today=date(2026, 12, 20))
    assert past.kind == "period" and past.period == ("ноябрь 2026", date(2026, 10, 28), SUM)
    assert look([tx("2026-10-28", "Аренда за октябрь 2026")], purpose="Аренда за ноябрь 2026", days=3).kind == ""


@pytest.mark.parametrize("status", [DocStatus.SIGNED, DocStatus.ACCEPTED, DocStatus.EXECUTED])
def test_signed_and_executed_are_payments(status):
    assert look(docs=[doc("7", status)]).kind == "recent"


@pytest.mark.parametrize("status", [DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE])
def test_unsigned_draft_is_waiting_and_not_paid(status):
    past = look(docs=[doc("7", status)])
    assert past.kind == "pending" and not past.recent and past.waiting[0].number == "7"


@pytest.mark.parametrize("status", [DocStatus.REJECTED, DocStatus.CANCELLED, DocStatus.EXPIRED])
def test_rejected_and_cancelled_are_nothing(status):
    assert look(docs=[doc("7", status)]).kind == ""


def test_the_document_itself_is_not_its_own_repeat():
    assert look(docs=[doc("7", DocStatus.DRAFT)], exclude="doc_7").kind == ""


def test_executed_document_and_its_row_are_one_payment():
    past = look([tx("2026-11-20", doc="doc_7")], [doc("7", DocStatus.EXECUTED, "2026-11-20")])
    assert past.recent == [(date(2026, 11, 20), "7")]


def test_another_payee_sum_and_fee_do_not_count():
    rows = [tx("2026-11-29", cp="cp_2"), tx("2026-11-29", amount="80.00"), tx("2026-11-29", category="bank_fee")]
    assert look(rows).kind == ""


def test_invoice_with_a_new_number_is_not_a_repeat_and_the_same_number_is():
    rows = [tx(f"2026-{m}-10", f"Оплата по счёту № СВ-26{m}. Услуги связи") for m in ("09", "10", "11")]
    assert look(rows, purpose="Оплата по счёту № СВ-2612 от 28.11.2026").kind == ""
    again = look(rows, purpose="Оплата по счёту № СВ-2610 от 28.10.2026")
    assert again.kind == "recent" and again.recent[-1][0] == date(2026, 10, 10)


def test_next_period_and_shape():
    assert repeats.next_period("Аренда за декабрь 2026. Без НДС") == "Аренда за январь 2027. Без НДС"
    assert repeats.purpose_shape("Аренда  за ноябрь 2026") == repeats.purpose_shape("аренда за октябрь 2026")
    assert repeats.period_of("Аренда за Ноябрь 2026") == "ноябрь 2026" and repeats.period_of("Аренда") == ""


def test_window_of_thirty_days_for_an_ordinary_payment():
    assert look([tx("2026-11-01")]).kind == "recent"
    assert look([tx(str(TODAY - timedelta(days=31)))]).kind == ""

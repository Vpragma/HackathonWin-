"""Ссылки из ответа помощника на экран банка: по ним — ровно то, о чём ответ."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from urllib.parse import urlencode


def analytics_link(date_from: date, date_to: date, *, category: str | None = None) -> str:
    """Экран «Аналитика» за тот же период и, если ответ об одной категории, — с ней."""
    params = {"from": date_from.isoformat(), "to": date_to.isoformat()}
    if category:
        params["category"] = category
    return "/analytics?" + urlencode(params)


def statement_link(
    date_from: date,
    date_to: date,
    *,
    query: str | None = None,
    direction: str | None = None,
    amount: Decimal | None = None,
    counterparty_id: str | None = None,
    account_id: str | None = None,
    category: str | None = None,
) -> str:
    """Экран «Операции» с тем же периодом и отбором. Имён и счетов в адресе нет — только номера записей банка."""
    params = {"from": date_from.isoformat(), "to": date_to.isoformat()}
    if query:
        params["q"] = query
    if direction:
        params["dir"] = direction
    if amount is not None:
        params["amount"] = f"{amount:.2f}"
    if counterparty_id:
        params["payee"] = counterparty_id
    if account_id:
        params["account"] = account_id
    if category:
        params["category"] = category
    return "/statement?" + urlencode(params)

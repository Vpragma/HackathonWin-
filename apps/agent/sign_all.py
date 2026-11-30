"""«Если подписать все: на счёте останется …» — строка над списком «Ждут подписи» (круг 3 проверяющих, А10).

    GET /v1/to-sign

Каждая карточка считает остаток так, будто других документов нет; сколько останется после всех, не было нигде. Считает код, в
Decimal: списания документов, которые можно подписать (на паузе антимошенника — не в счёт), по счетам, против «доступно» из
банка. Число экран показывает готовой строкой и сам ничего не складывает. Где к счёту есть овердрафт — речь о своих деньгах.
"""

# ruff: noqa: E501  — длинные строки: пояснения

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from apps.agent import texts
from apps.agent.api import identify
from apps.common.bank import Account, Balance, BankError, DocStatus, Document
from apps.common.money import format_money

router = APIRouter(prefix="/v1", tags=["помощник"])

ZERO = Decimal("0.00")
# эти документы списывают деньги сразу после подписи; регулярный платёж, шаблон, счёт покупателю, карта — нет
DEBITS = frozenset(
    {"payment_order", "budget_payment", "own_transfer", "fx_order", "salary", "payment_batch", "deposit_order", "loan_repayment"}
)


@dataclass(frozen=True)
class Total:
    """Один счёт: сколько спишется по всем документам и что останется."""

    account: str
    currency: str
    documents: int
    debit: Decimal
    after: Decimal  # «доступно» минус все списания, вместе с овердрафтом
    overdraft: Decimal

    @property
    def own(self) -> Decimal:
        return self.after - self.overdraft


def cost(doc: Document) -> Decimal:
    """Сколько спишется: сумма вместе с комиссией, у заявки без суммы — её плата (справка)."""
    if doc.type in DEBITS:
        if doc.total_debit is not None:
            return doc.total_debit
        return (doc.amount or ZERO) + (doc.fee or ZERO)
    return doc.fee or ZERO if doc.amount is None else ZERO


def signable(docs: Iterable[Document]) -> list[Document]:
    return [d for d in docs if d.fraud_hold is None]


def totals(docs: Iterable[Document], accounts: list[Account], balances: dict[str, Balance]) -> list[Total]:
    default = next((a for a in accounts if a.is_default), accounts[0] if accounts else None)
    sums: dict[str, list[Decimal]] = {}
    for doc in signable(docs):
        spent = cost(doc)
        account = doc.payer.account_id if doc.payer is not None else default.id if default is not None else ""
        if spent > 0 and account in balances:
            sums.setdefault(account, []).append(spent)
    by_id = {a.id: a for a in accounts}
    out = []
    for account, spent in sums.items():
        bal = balances[account]
        debit = sum(spent, ZERO)
        out.append(Total(by_id[account].title, str(bal.currency.value), len(spent), debit, bal.available - debit, bal.overdraft or ZERO))
    return out


def line(total: Total, *, named: bool) -> dict[str, str]:
    """Строка экрана. Не хватает — сказано сколько; свои деньги кончились, дальше овердрафт — тоже прямо."""
    values = {
        "account": total.account, "after": format_money(total.after, total.currency), "own": format_money(total.own, total.currency),
        "short": format_money(-total.after, total.currency), "debt": format_money(-total.own, total.currency),
    }  # fmt: skip
    if total.after < 0:
        key = "short"
    elif not total.overdraft:
        key = "after"
    else:
        key = "own" if total.own >= 0 else "debt"
    text = texts.t(f"sign_all.{key}", **values)
    if named:
        text = texts.t("sign_all.account", text=text, account=total.account)
    return {"text": text, "tone": "warn" if key in ("short", "debt") else "calm"}


@router.get("/to-sign")
async def to_sign(request: Request, authorization: str | None = Header(default=None)):
    """Что останется на счетах, если подписать всё, что ждёт. Один документ или банк не ответил — строк нет."""
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    svc = request.app.state.agent
    gw = svc.connector.gateway(ident.access_token, channel="agent", bank=ident.bank or None)
    try:
        docs = [*await gw.list_documents(status=DocStatus.DRAFT), *await gw.list_documents(status=DocStatus.AWAITING_SIGNATURE)]
        spending = [d for d in signable(docs) if cost(d) > 0]
        if len(spending) < 2:
            return {"documents": len(spending), "lines": []}
        accounts = await gw.list_accounts()
        used = {d.payer.account_id for d in spending if d.payer is not None} | {a.id for a in accounts if a.is_default}
        balances = {a.id: await gw.get_balance(a.id) for a in accounts if a.id in used}
    except BankError:
        return {"documents": 0, "lines": []}
    found = totals(docs, accounts, balances)
    return {"documents": len(spending), "lines": [line(x, named=len(found) > 1) for x in found]}


__all__ = ["Total", "cost", "line", "router", "to_sign", "totals"]

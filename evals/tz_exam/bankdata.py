"""Данные банка из ТЗ для экзамена: строки документов клиента, остатки, контрагенты и отбор по разметке фразы.

Источник — тот же TzBank, что поднимает прогон (свой набор сайта work/tz/data-v2). Деньги — Decimal.
Поступление — документ, где получатель — счёт клиента, а плательщик — не он (как в переходнике банка из ТЗ);
плательщик узнаётся по УНП из справочника.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "work" / "tz" / "data-v2"
NOW = "2026-12-02T12:00:00+03:00"
TODAY = date(2026, 12, 2)
MAIN = 2000000020

STATUSES = ("Черновик", "Готов к подписанию", "Принят банком", "Исполнен", "Отклонен")
WAITING = ("Черновик", "Готов к подписанию")  # документ ждёт человека: новый такой же — дубль
EXECUTED = "Исполнен"


def dec(text: Any) -> Decimal | None:
    try:
        return Decimal(str(text).strip()) if text not in (None, "") else None
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class Row:
    id: str
    day: date | None
    status: str
    direction: str  # debit — платёж клиента, credit — поступление
    party: str  # получатель платежа или плательщик поступления
    amount: Decimal | None
    account: str  # последние 4 цифры счёта клиента (списания или зачисления)
    purpose: str
    why: str


def _attr(doc: dict[str, Any], name: str) -> str:
    return next((str(a.get("value") or "") for a in doc.get("attributes") or [] if a.get("enumName") == name), "")


def _day(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%d.%m.%Y").date()  # noqa: DTZ007 — дата без времени
    except ValueError:
        return None


class BankFacts:
    """Снимок данных клиента банка из ТЗ для проверок (без сети, только чтение)."""

    def __init__(self, bank: Any) -> None:
        self.bank = bank
        self.by_unp = {str(r.get("unp")): str(r.get("name")) for r in bank.directory}

    @classmethod
    def load(cls, data_dir: Path = DATA_DIR) -> BankFacts:
        from apps.common.clock import FixedClock
        from apps.mockbank_tz.store import TzBank

        return cls(TzBank(data_dir, FixedClock(NOW), processing_delay_ms=0))

    # --- счета и остатки -----------------------------------------------------------------------------------------
    def accounts(self, cid: int) -> list[str]:
        return [str(a) for a in (self.bank.clients.get(cid) or {}).get("accounts") or []]

    def suffixes(self, cid: int) -> list[str]:
        return [a[-4:] for a in self.accounts(cid)]

    def balances(self, cid: int) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for acc in self.accounts(cid):
            value = self.bank.balances.get((cid, acc))
            if value is not None:
                out[acc[-4:]] = Decimal(value)
        return out

    # --- документы -----------------------------------------------------------------------------------------------
    def rows(self, cid: int) -> list[Row]:
        own = set(self.accounts(cid))
        out: list[Row] = []
        for doc in self.bank.documents.get(cid, []):
            cust = _attr(doc, "COMMON_COLUMNS_CUSTOMER_ACCOUNT")
            payee_acc = _attr(doc, "COMMON_COLUMNS_CONTRAGENT_ACCOUNT")
            incoming = payee_acc in own and cust not in own
            st = doc.get("status") or {}
            status = str(st.get("name") or "") if isinstance(st, dict) else str(st)
            why = str(st.get("businessDescription") or "") if isinstance(st, dict) else ""
            if incoming:
                unp = _attr(doc, "COMMON_COLUMNS_CUSTOMER_UNP")
                party, account = self.by_unp.get(unp, f"Плательщик, УНП {unp}"), payee_acc[-4:]
            else:
                party, account = _attr(doc, "COMMON_COLUMNS_CONTRAGENT"), cust[-4:]
            out.append(Row(id=str(doc.get("id")), day=_day(_attr(doc, "COMMON_COLUMNS_DOC_DATE")), status=status,
                           direction="credit" if incoming else "debit", party=party,
                           amount=dec(_attr(doc, "COMMON_COLUMNS_AMOUNT")), account=account,
                           purpose=_attr(doc, "PAYMENT_PURPOSE"), why=why))  # fmt: skip
        return out

    def parties(self, cid: int) -> list[str]:
        """Контрагенты клиента: справочник банка, получатели платежей и плательщики поступлений."""
        names: list[str] = []
        ids = set(self.bank.links.get(cid, []))
        for r in self.bank.directory:
            if r.get("counterparty_id") in ids and str(r.get("name")) not in names:
                names.append(str(r.get("name")))
        for row in self.rows(cid):
            if row.party and row.party not in names and not row.party.startswith("Плательщик"):
                names.append(row.party)
        return names

    def all_names(self) -> list[str]:
        """Все контрагенты банка (и чужие): «нарочно неизвестный» не должен быть своим, но может быть чужим."""
        return sorted({str(r.get("name")) for r in self.bank.directory})

    # --- отбор по разметке ---------------------------------------------------------------------------------------
    def select(self, cid: int, part: dict[str, Any], period: tuple[date, date] | None = None,
               statuses: tuple[str, ...] | None = None) -> list[Row]:  # fmt: skip
        """Документы клиента, подходящие под часть разметки: период, счета, направление, статусы, контрагент."""
        rows = self.rows(cid)
        if period is not None:
            lo, hi = period
            rows = [r for r in rows if r.day is not None and lo <= r.day <= hi]
        accs = part.get("accounts")
        if accs:
            rows = [r for r in rows if r.account in accs]
        if part.get("direction"):
            rows = [r for r in rows if r.direction == part["direction"]]
        if statuses:
            rows = [r for r in rows if r.status in statuses]
        payee = part.get("payee")
        if payee and not part.get("payee_unknown"):
            rows = [r for r in rows if r.party == payee]
        elif payee:
            rows = []
        return rows


def periods(part: dict[str, Any]) -> list[tuple[date, date]]:
    """Все допустимые толкования периода части разметки (основное и запасные)."""
    out: list[tuple[date, date]] = []
    for p in [part.get("period"), *(part.get("period_alt") or [])]:
        if not p:
            continue
        lo, hi = date.fromisoformat(p["from"]), date.fromisoformat(p["to"])
        if (lo, hi) not in out:
            out.append((lo, hi))
    return out


def total(rows: list[Row]) -> Decimal:
    return sum((r.amount for r in rows if r.amount is not None), Decimal("0"))

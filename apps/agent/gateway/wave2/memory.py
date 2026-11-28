"""Банк в памяти: чтение второй волны. Данные второй волны лежат рядом с данными банка (`bank.wave2`)
и добавляются `extend_memory_bank` поверх `build_demo_bank` — клиенты, счета и контрагенты остаются прежними.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from apps.agent.gateway.memory import MemoryBank, MemoryGateway
from apps.common.bank import BankError, BankErrorCode, DocStatus, Document, Transaction
from apps.common.bank_wave2 import (
    AcquiringSummary,
    AcquiringTerminal,
    Card,
    CreditOffer,
    Deposit,
    DepositOffer,
    Employee,
    PaymentSchedule,
    PaymentTemplate,
    ScheduleRule,
    Statement,
)
from apps.common.money import Currency, q

D = Decimal
Z = Decimal("0.00")


@dataclass
class Settlement:
    """Зачисление по эквайрингу за день: продажи, комиссия, число операций."""

    day: date
    terminal_id: str
    terminal_title: str
    gross: Decimal
    fee: Decimal
    count: int


@dataclass
class Wave2Data:
    cards: list[Card] = field(default_factory=list)
    employees: list[Employee] = field(default_factory=list)
    templates: list[PaymentTemplate] = field(default_factory=list)
    schedules: list[PaymentSchedule] = field(default_factory=list)
    deposits: list[Deposit] = field(default_factory=list)
    credit_offers: list[CreditOffer] = field(default_factory=list)
    settlements: list[Settlement] = field(default_factory=list)


def _next_monthly(today: date, day: int) -> date:
    when = date(today.year, today.month, day)
    if when <= today:
        month = today.month % 12 + 1
        when = date(today.year + (today.month == 12), month, day)
    while when.weekday() >= 5:
        when += timedelta(days=1)
    return when


def extend_memory_bank(bank: MemoryBank) -> MemoryBank:
    """Добавить данные второй волны в банк из `demo_data.build_demo_bank`. Все люди и номера вымышлены."""
    today = bank.clock.today()
    main = bank.clients.get("cl_main")
    second = bank.clients.get("cl_second")
    bank.deposit_offers = [  # type: ignore[attr-defined]
        DepositOffer(id="dpo_1m", title="Бизнес-резерв 1 месяц", currency=Currency.BYN, rate_percent=D("8.5"),
                     term_days=30, min_amount=D("1000.00")),
        DepositOffer(id="dpo_3m", title="Бизнес-резерв 3 месяца", currency=Currency.BYN, rate_percent=D("9.5"),
                     term_days=90, min_amount=D("1000.00")),
        DepositOffer(id="dpo_flex", title="Гибкий остаток", currency=Currency.BYN, rate_percent=D("6.0"),
                     term_days=30, min_amount=D("500.00"), early_withdrawal=True),
    ]  # fmt: skip
    data: dict[str, Wave2Data] = {}
    if main is not None:
        settlements = []
        day = today - timedelta(days=21)
        n = 0
        while day < today:
            if day.weekday() < 5:
                n += 1
                gross = q(D(300 + (n * 137) % 900))
                settlements.append(Settlement(day, "term_001", "Терминал 001, магазин", gross, q(gross * D("0.018")),
                                              3 + n % 6))  # fmt: skip
            day += timedelta(days=1)
        last_salary = date(today.year, today.month, 5) if today.day > 5 else today - timedelta(days=30)
        data["cl_main"] = Wave2Data(
            cards=[Card(id="card_0001", account_id="acc_byn", title="Бизнес-карта", masked_number="**** 4821",
                        holder="ALINA SAVITSKAYA", expires="09/28", daily_limit=D("3000.00"))],
            employees=[
                Employee(id="emp_0001", name="Новик Игорь Васильевич", position="Сборщик", salary=D("1400.00"),
                         last_paid_at=last_salary, account_iban=""),
                Employee(id="emp_0002", name="Жук Марина Олеговна", position="Менеджер", salary=D("1100.00"),
                         last_paid_at=last_salary, account_iban=""),
            ],
            templates=[PaymentTemplate(id="tpl_rent", title="Аренда — Ковалёв", from_account_id="acc_byn",
                                       counterparty_id="cp_kovalev", amount=D("800.00"),
                                       purpose="Аренда помещения по договору № 12-А. Без НДС")],
            schedules=[PaymentSchedule(id="sch_rent", title="Аренда 5-го числа", from_account_id="acc_byn",
                                       counterparty_id="cp_kovalev", amount=D("800.00"),
                                       purpose="Аренда помещения по договору № 12-А. Без НДС",
                                       rule=ScheduleRule(kind="monthly", day=5), next_date=_next_monthly(today, 5))],
            credit_offers=[
                CreditOffer(id="cro_overdraft", kind="overdraft", title="Овердрафт к расчётному счёту BYN",
                            limit=D("3000.00"), rate_percent=D("14.5"), term_months=12,
                            conditions="Погашение поступлениями на счёт, без залога"),
                CreditOffer(id="cro_credit", kind="credit", title="Кредит на пополнение оборотных средств",
                            limit=D("20000.00"), rate_percent=D("16.0"), term_months=24,
                            conditions="Погашение ежемесячно равными долями"),
            ],
            settlements=settlements,
        )  # fmt: skip
    if second is not None:
        acc = next(iter(second.accounts), "")
        data["cl_second"] = Wave2Data(cards=[Card(id="card_0002", account_id=acc, title="Бизнес-карта",
                                                  masked_number="**** 7302", expires="03/29")])  # fmt: skip
    bank.wave2 = data  # type: ignore[attr-defined]
    return bank


class MemoryGatewayWave2(MemoryGateway):
    """`BankGatewayWave2` банка в памяти: чтение второй волны по тому же пропуску «access»."""

    def _w2(self, method: str) -> tuple[Any, Wave2Data]:
        client = self._client(method)
        store: dict[str, Wave2Data] = getattr(self.bank, "wave2", {})
        return client, store.get(client.profile.id) or Wave2Data()

    async def list_cards(self) -> list[Card]:
        return self._copy(self._w2("list_cards")[1].cards)

    async def list_employees(self) -> list[Employee]:
        return self._copy(self._w2("list_employees")[1].employees)

    async def list_templates(self) -> list[PaymentTemplate]:
        return self._copy(self._w2("list_templates")[1].templates)

    async def list_schedules(self, *, status: str | None = None) -> list[PaymentSchedule]:
        rows = self._w2("list_schedules")[1].schedules
        return self._copy([s for s in rows if status is None or s.status == status])

    async def list_deposit_offers(self) -> list[DepositOffer]:
        self._client("list_deposit_offers")
        return self._copy(list(getattr(self.bank, "deposit_offers", [])))

    async def list_deposits(self) -> list[Deposit]:
        return self._copy(self._w2("list_deposits")[1].deposits)

    async def list_credit_offers(self) -> list[CreditOffer]:
        return self._copy(self._w2("list_credit_offers")[1].credit_offers)

    async def get_acquiring_summary(self, date_from: date, date_to: date) -> AcquiringSummary:
        _, data = self._w2("get_acquiring_summary")
        rows = [s for s in data.settlements if date_from <= s.day <= date_to]
        terminals: dict[str, AcquiringTerminal] = {}
        for s in rows:
            t = terminals.setdefault(s.terminal_id, AcquiringTerminal(id=s.terminal_id, title=s.terminal_title,
                                                                      total=Z, fee=Z, count=0))  # fmt: skip
            t.total, t.fee, t.count = q(t.total + s.gross), q(t.fee + s.fee), t.count + s.count
        total, fee = q(sum((s.gross for s in rows), Z)), q(sum((s.fee for s in rows), Z))
        return AcquiringSummary(date_from=date_from, date_to=date_to, total=total, fee_total=fee,
                                net_total=q(total - fee), count=sum(s.count for s in rows),
                                terminals=list(terminals.values()))  # fmt: skip

    async def get_statement(self, account_id: str, date_from: date, date_to: date) -> Statement:
        client = self._client("get_statement")
        if account_id not in client.accounts:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        acc, bal = client.accounts[account_id], client.balances[account_id]
        rows = sorted((t for t in client.transactions if t.account_id == account_id), key=lambda t: t.booked_at)

        def signed(t: Transaction) -> Decimal:
            return t.amount if t.direction == "credit" else -t.amount

        after = sum((signed(t) for t in rows if t.booked_at.date() > date_to), Z)
        inside = [t for t in rows if date_from <= t.booked_at.date() <= date_to]
        closing = q(bal.balance - after)
        debit = q(sum((t.amount for t in inside if t.direction == "debit"), Z))
        credit = q(sum((t.amount for t in inside if t.direction == "credit"), Z))
        return Statement(account_id=account_id, currency=acc.currency, date_from=date_from, date_to=date_to,
                         opening_balance=q(closing + debit - credit), closing_balance=closing, turnover_debit=debit,
                         turnover_credit=credit, transactions=self._copy(inside),
                         generated_at=self.bank.clock.now())  # fmt: skip

    async def list_transactions_by_category(
        self, account_id: str, date_from: date, date_to: date, category: str, *, limit: int = 500
    ) -> list[Transaction]:
        client = self._client("list_transactions_by_category")
        if account_id not in client.accounts:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        rows = [t for t in client.transactions if t.account_id == account_id and t.category == category
                and date_from <= t.booked_at.date() <= date_to]  # fmt: skip
        rows.sort(key=lambda t: t.booked_at, reverse=True)
        return self._copy(rows[:limit])

    async def list_documents_by_type(
        self, doc_type: str, *, status: DocStatus | None = None, limit: int = 50
    ) -> list[Document]:
        client = self._client("list_documents_by_type")
        rows = [self.bank._refresh(client, d) for d in client.documents.values() if d.type == doc_type]
        rows = [d for d in rows if status is None or d.status == status]
        rows.sort(key=lambda d: d.created_at, reverse=True)
        return self._copy(rows[:limit])

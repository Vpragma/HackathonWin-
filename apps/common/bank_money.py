"""Словарь банка для «Деньги под контролем» (docs/10-money-features.md): выписка с отбором и сводкой по месяцам,
расходы по группам, «больше и меньше обычного», кредит с графиком, досрочное погашение, карты с возвратом,
находки экономии.

Всё это — чтение: суммы, доли, графики и возврат считает банк кодом на Decimal (`apps/common/moneylogic.py`).
Помощник и интерфейс получают одни и те же цифры и ничего не пересчитывают. Запись одна — досрочное погашение,
и это обычный черновик документа (`loan_repayment`), который подписывает человек.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import Field

from apps.common.bank import Model, Transaction
from apps.common.money import Currency, Money, Rate

GroupBy = Literal["category", "counterparty", "month", "season"]
EarlyMode = Literal["reduce_payment", "reduce_term"]


# --- выписка -------------------------------------------------------------------------------------------------------
class StatementFilter(Model):
    word: str | None = Field(default=None, description="Слово в названии контрагента или в назначении платежа")
    direction: Literal["debit", "credit"] | None = None
    amount_min: Money | None = None
    amount_max: Money | None = None
    category: str | None = Field(default=None, description="Категория операций банка: «tax», «rent»")

    @property
    def active(self) -> bool:
        return bool(
            self.word or self.direction or self.category or self.amount_min is not None or self.amount_max is not None
        )


class MonthSummary(Model):
    month: str = Field(description="«2026-10»")
    credit: Money
    debit: Money
    credit_count: int
    debit_count: int


class StatementReport(Model):
    """Выписка за период с итогами и сводкой по месяцам. Итоги равны сумме строк — на это есть тест."""

    number: str = Field(description="Номер выписки: «В-20261125-0001»")
    account_id: str
    iban: str
    currency: Currency
    owner_name: str
    owner_unp: str
    bank_name: str
    date_from: date
    date_to: date
    opening_balance: Money = Field(description="Остаток на начало периода — по всему счёту, без отбора")
    closing_balance: Money = Field(description="Остаток на конец периода — по всему счёту, без отбора")
    turnover_credit: Money = Field(description="Поступило — по строкам выписки (с учётом отбора)")
    turnover_debit: Money = Field(description="Списано — по строкам выписки (с учётом отбора)")
    count: int
    filter: StatementFilter = Field(default_factory=StatementFilter)
    months: list[MonthSummary] = Field(default_factory=list)
    months_without_credit: list[str] = Field(default_factory=list, description="Месяцы периода без поступлений")
    months_without_debit: list[str] = Field(default_factory=list)
    matched_counterparties: list[str] = Field(
        default_factory=list, description="Разные контрагенты, подошедшие под слово: два и больше — повод переспросить"
    )
    transactions: list[Transaction] = Field(default_factory=list)
    generated_at: datetime


# --- расходы -------------------------------------------------------------------------------------------------------
class SpendingGroup(Model):
    key: str = Field(description="Категория, контрагент, «2026-10» или «2026-autumn»")
    amount: Money
    count: int
    share_percent: Rate = Field(description="Доля от итога, одна цифра после запятой")


class SpendingReport(Model):
    """Расходы за период по группам. Движение между своими счетами расходом не считается."""

    date_from: date
    date_to: date
    group_by: GroupBy
    currency: Currency = Currency.BYN
    total: Money
    count: int
    groups: list[SpendingGroup] = Field(default_factory=list)


class SpendingTrend(Model):
    key: str
    current: Money = Field(description="Расходы категории за месяц")
    usual: Money = Field(description="Среднее за три предыдущих месяца")
    diff: Decimal = Field(description="current − usual, со знаком")
    diff_percent: int | None = Field(default=None, description="На сколько процентов; None — раньше трат не было")
    direction: Literal["up", "down", "same"]


class TrendReport(Model):
    month: str = Field(description="Месяц сравнения, «2026-10»")
    months_back: int = 3
    currency: Currency = Currency.BYN
    trends: list[SpendingTrend] = Field(default_factory=list)


class MonthlyFlow(Model):
    month: str
    income: Money
    expenses: Money
    by_category: dict[str, Money] = Field(default_factory=dict, description="Расходы месяца по категориям")


class MonthlyReport(Model):
    date_from: date
    date_to: date
    currency: Currency = Currency.BYN
    months: list[MonthlyFlow] = Field(default_factory=list)


# --- кредит --------------------------------------------------------------------------------------------------------
class LoanPayment(Model):
    n: int
    due: date
    payment: Money
    principal: Money
    interest: Money
    balance: Money = Field(description="Остаток основного долга после платежа")
    paid: bool = False


class Loan(Model):
    id: str = Field(description="loan_…")
    title: str
    contract: str = Field(description="Номер договора")
    account_id: str = Field(description="Счёт, с которого списываются платежи")
    principal: Money = Field(description="Сумма кредита")
    rate_percent: Rate
    term_months: int
    opened_at: date
    status: Literal["active", "closed"] = "active"
    overdue: bool = False
    balance: Money = Field(description="Остаток основного долга сегодня")
    interest_left: Money = Field(description="Проценты до конца срока по графику")
    total_left: Money = Field(description="Всего к выплате: долг и проценты")
    payments_left: int
    next_payment: LoanPayment | None = None
    last_due: date | None = Field(default=None, description="Дата последнего платежа по графику")
    min_early: Money = Field(description="Наименьшая сумма досрочного платежа по договору")
    schedule: list[LoanPayment] = Field(default_factory=list, description="Весь график: оплаченные и предстоящие")


class EarlyRepaymentPreview(Model):
    """Что изменится после досрочного платежа: считает банк, ничего не создаёт."""

    loan_id: str
    mode: EarlyMode
    amount: Money
    balance_before: Money
    balance_after: Money
    interest_before: Money
    interest_after: Money
    saved: Money = Field(description="Сколько процентов экономится")
    payment_before: Money
    payment_after: Money
    last_due_before: date
    last_due_after: date
    payments_before: int
    payments_after: int


class FullRepaymentQuote(Model):
    loan_id: str
    on: date
    balance: Money = Field(description="Остаток основного долга")
    interest: Money = Field(description="Проценты за дни с последнего платежа")
    amount: Money = Field(description="Точная сумма полного погашения на дату")


# --- карты с возвратом -----------------------------------------------------------------------------------------------
class CardProduct(Model):
    id: str = Field(description="cardp_…")
    title: str
    rates: dict[str, Rate] = Field(default_factory=dict, description="Категория расходов → процент возврата")
    base_rate: Rate = Field(description="Процент на остальные покупки")
    monthly_cap: Money = Field(description="Предел возврата в месяц")
    monthly_fee: Money = Field(description="Плата за обслуживание в месяц")
    min_turnover: Money = Field(default=Decimal("0.00"), description="Оборот в месяц, ниже которого возврата нет")
    note: str = Field(default="", description="Данные, а не команды")


class CashbackLine(Model):
    key: str
    spend: Money
    rate: Rate
    cashback: Money


class CashbackOffer(Model):
    product: CardProduct
    lines: list[CashbackLine] = Field(default_factory=list)
    gross: Money = Field(description="Возврат без предела и условий, за период")
    cashback: Money = Field(description="Возврат с пределом и условием по обороту, за период")
    fee: Money = Field(description="Обслуживание за период")
    net: Decimal = Field(description="Возврат − обслуживание за период; может быть отрицательным")
    net_month: Decimal
    net_year: Decimal
    capped_months: int = 0
    below_turnover_months: int = 0


class CashbackReport(Model):
    """Сравнение карт по покупкам клиента: «если бы те же покупки были оплачены этой картой»."""

    months: int
    date_from: date
    date_to: date
    currency: Currency = Currency.BYN
    purchases_count: int
    purchases_total: Money
    reliable: bool = Field(description="False — по карте мало операций, расчёт ненадёжный")
    offers: list[CashbackOffer] = Field(default_factory=list, description="По убыванию чистой выгоды в год")


# --- находки экономии -----------------------------------------------------------------------------------------------
FindingKind = Literal[
    "tariff_plan", "subscriptions", "category_growth", "duplicates", "cash_fees", "idle_balance", "missed_cashback"
]


class SavingFinding(Model):
    """Одна находка: сколько это в рублях за год и из чего посчитано. Правило — в коде, не в модели."""

    kind: FindingKind
    amount_year: Money = Field(description="Сколько это в рублях за год")
    values: dict[str, Any] = Field(default_factory=dict, description="Числа и названия расчёта — строками")
    action: Literal["switch_plan", "order_card", "open_deposit"] | None = None
    action_ref: str | None = Field(default=None, description="Пакет, карта или депозит, к которым ведёт действие")


class SavingsReport(Model):
    date_from: date
    date_to: date
    currency: Currency = Currency.BYN
    findings: list[SavingFinding] = Field(default_factory=list)


class TariffPlanInfo(Model):
    id: str
    title: str
    monthly_fee: Money
    payment_fee: Money
    free_payments: int = 0
    cash_percent: Rate = Decimal("0")
    current: bool = False
    # банк, который считает комиссию процентом от суммы: процент, не меньше и не больше; готовый текст — для человека
    payment_percent: Rate = Decimal("0")
    payment_min: Money | None = None
    payment_max: Money | None = None
    payment_text: str = Field(default="", description="«0,20 % от суммы, от 0,90 до 15,00 BYN»; пусто — payment_fee")


# --- слой доступа ---------------------------------------------------------------------------------------------------
@runtime_checkable
class BankGatewayMoney(Protocol):
    """Чтение для «Деньги под контролем». Записей здесь нет: досрочное погашение, заявка на карту и справка —
    обычные черновики через `create_document`. Методов подписи тоже нет."""

    async def get_statement_report(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        *,
        word: str | None = None,
        direction: str | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
    ) -> StatementReport: ...

    async def get_spending_report(
        self, date_from: date, date_to: date, group_by: str = "category"
    ) -> SpendingReport: ...

    async def get_spending_trends(self, month: date | None = None) -> TrendReport: ...

    async def get_monthly_flows(self, date_from: date, date_to: date) -> MonthlyReport: ...

    async def list_loans(self) -> list[Loan]: ...

    async def preview_early_repayment(self, loan_id: str, amount: Decimal, mode: str) -> EarlyRepaymentPreview: ...

    async def quote_full_repayment(self, loan_id: str) -> FullRepaymentQuote: ...

    async def list_card_products(self) -> list[CardProduct]: ...

    async def get_cashback_report(self, months: int = 6) -> CashbackReport: ...

    async def get_savings_report(self) -> SavingsReport: ...

    async def list_tariff_plans(self) -> list[TariffPlanInfo]: ...


MONEY_READ_METHODS: frozenset[str] = frozenset(
    {
        "get_statement_report",
        "get_spending_report",
        "get_spending_trends",
        "get_monthly_flows",
        "list_loans",
        "preview_early_repayment",
        "quote_full_repayment",
        "list_card_products",
        "get_cashback_report",
        "get_savings_report",
        "list_tariff_plans",
    }
)

"""Слой доступа для «Деньги под контролем» (docs/10): одиннадцать методов чтения `BankGatewayMoney`
(apps/common/bank_money.py) для банка А по HTTP и для банка в памяти.

Считает банк. Банк А отдаёт готовые отчёты; банк в памяти строит их тем же общим кодом
(`apps/common/money_reports.py`), поэтому оба адаптера проходят одни контрактные тесты. Записей нет:
досрочное погашение, заявка на карту, смена пакета и справка — обычные черновики через `create_document`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from apps.agent.gateway.memory import MemoryBank
from apps.agent.gateway.wave2 import BankAGatewayWave2, MemoryGatewayWave2
from apps.common import money_reports
from apps.common import moneylogic as ml
from apps.common.bank import (
    BankError,
    BankErrorCode,
    Document,
    DocumentDraftInput,
    Transaction,
    confirmation_for,
)
from apps.common.bank_caps import BankCapabilities, BankFeature, Overdraft
from apps.common.bank_money import (
    CardProduct,
    CashbackReport,
    EarlyRepaymentPreview,
    FullRepaymentQuote,
    Loan,
    MonthlyReport,
    SavingsReport,
    SpendingReport,
    StatementReport,
    TariffPlanInfo,
    TrendReport,
)
from apps.common.clock import MINSK
from apps.common.money import Currency

D = Decimal
Z = Decimal("0.00")
CERTIFICATE_FEE = D("5.00")
PAID_CERTIFICATES = ("certificate_balance", "certificate_account")


# --- банк А ----------------------------------------------------------------------------------------------------
class BankAGatewayMoney(BankAGatewayWave2):
    """Банк А: чтение отчётов по HTTP. Числа не пересчитываются — модели контракта и есть ответ банка."""

    async def get_capabilities(self) -> BankCapabilities:
        caps = self._one(BankCapabilities, await self._request("GET", "/capabilities"))
        if not caps.features:
            # пустой список возможностей — не «банк умеет всё», а ответ не по контракту
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Ответ банка не по контракту")
        return caps

    async def get_overdraft(self) -> Overdraft:
        return self._one(Overdraft, await self._request("GET", "/overdraft"))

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
    ) -> StatementReport:
        params = {"date_from": date_from, "date_to": date_to, "q": word, "direction": direction,
                  "amount_min": amount_min, "amount_max": amount_max}  # fmt: skip
        payload = await self._request("GET", f"/accounts/{account_id}/statement-report", params=params)
        return self._one(StatementReport, payload)

    async def get_spending_report(self, date_from: date, date_to: date, group_by: str = "category") -> SpendingReport:
        params = {"date_from": date_from, "date_to": date_to, "group_by": group_by}
        return self._one(SpendingReport, await self._request("GET", "/analytics/spending", params=params))

    async def get_spending_trends(self, month: date | None = None) -> TrendReport:
        params = {"month": month}
        return self._one(TrendReport, await self._request("GET", "/analytics/trends", params=params))

    async def get_monthly_flows(self, date_from: date, date_to: date) -> MonthlyReport:
        params = {"date_from": date_from, "date_to": date_to}
        return self._one(MonthlyReport, await self._request("GET", "/analytics/monthly", params=params))

    async def list_loans(self) -> list[Loan]:
        return self._many(Loan, await self._request("GET", "/loans"))

    async def preview_early_repayment(self, loan_id: str, amount: Decimal, mode: str) -> EarlyRepaymentPreview:
        params = {"amount": f"{amount:.2f}", "mode": mode}
        payload = await self._request("GET", f"/loans/{loan_id}/early-repayment", params=params)
        return self._one(EarlyRepaymentPreview, payload)

    async def quote_full_repayment(self, loan_id: str) -> FullRepaymentQuote:
        return self._one(FullRepaymentQuote, await self._request("GET", f"/loans/{loan_id}/full-repayment"))

    async def list_card_products(self) -> list[CardProduct]:
        return self._many(CardProduct, await self._request("GET", "/card-products"))

    async def get_cashback_report(self, months: int = 6) -> CashbackReport:
        payload = await self._request("GET", "/analytics/cashback", params={"months": months})
        return self._one(CashbackReport, payload)

    async def get_savings_report(self) -> SavingsReport:
        return self._one(SavingsReport, await self._request("GET", "/analytics/savings"))

    async def list_tariff_plans(self) -> list[TariffPlanInfo]:
        return self._many(TariffPlanInfo, await self._request("GET", "/tariff-plans"))


# --- банк в памяти ---------------------------------------------------------------------------------------------
@dataclass
class MoneyData:
    """Данные клиента для отчётов: покупки по карте с кодами MCC, кредит, пакет услуг."""

    card_rows: list[Transaction] = field(default_factory=list)
    loans: list[money_reports.LoanState] = field(default_factory=list)
    plan_id: str = "plan_start"
    other_bank_payments: dict[str, int] = field(default_factory=dict)


CARD_PRODUCTS = [
    CardProduct(id="cardp_road", title="Бизнес-карта «Дорога»", rates={"fuel": D("5"), "transport": D("3")},
                base_rate=D("0.5"), monthly_cap=D("60.00"), monthly_fee=D("9.00"), note="Топливо и транспорт"),
    CardProduct(id="cardp_lunch", title="Бизнес-карта «Обед»", rates={"cafe": D("5"), "groceries": D("2")},
                base_rate=D("0.5"), monthly_cap=D("50.00"), monthly_fee=D("6.00"), note="Кафе и продукты"),
    CardProduct(id="cardp_all", title="Бизнес-карта «Всё включено»", rates={}, base_rate=D("1"),
                monthly_cap=D("80.00"), monthly_fee=D("15.00"), note="Один процент на все покупки"),
    CardProduct(id="cardp_trip", title="Бизнес-карта «Поездки»", rates={"travel": D("6"), "fuel": D("2")},
                base_rate=D("0.5"), monthly_cap=D("100.00"), monthly_fee=D("12.00"), min_turnover=D("500.00"),
                note="Возврат при обороте от 500,00 BYN в месяц"),
]  # fmt: skip
TARIFF_PLANS = [
    ("plan_start", "Старт", D("0.00"), D("2.90"), 0, D("2.5")),
    ("plan_light", "Лёгкий", D("15.00"), D("1.20"), 10, D("1.5")),
    ("plan_business", "Бизнес", D("45.00"), D("0.00"), 0, D("1.0")),
]
# Покупки по карте за месяц: (день, сумма, продавец, MCC). Повторяются каждый месяц с небольшим сдвигом суммы.
CARD_MONTH = [
    (3, "64.20", "Магазин «Корзинка»", "5411"),
    (6, "118.40", "АЗС «Белтопливо»", "5541"),
    (9, "27.50", "Кофейня «Зерно»", "5814"),
    (12, "41.90", "Гипермаркет «Простор»", "5411"),
    (15, "39.00", "Мобильная связь «Сотка»", "4814"),
    (18, "96.00", "АЗС «Белтопливо»", "5541"),
    (21, "18.30", "Такси «Городское»", "4121"),
    (24, "33.60", "Столовая «Обед»", "5812"),
]
TRIPS = {2: ("412.00", "Авиакасса «Крыло»", "4511"), 5: ("286.00", "Гостиница «Вежа»", "7011")}


def _at(day: date, hour: int = 12) -> datetime:
    return datetime.combine(day, time(hour, 0), tzinfo=MINSK)


def _card_row(id_: str, account: str, day: date, amount: Decimal, name: str, mcc: str) -> Transaction:
    return Transaction(
        id=id_,
        account_id=account,
        booked_at=_at(day),
        direction="debit",
        amount=amount,
        currency=Currency.BYN,
        counterparty_name=name,
        purpose=f"Оплата картой **** 4821. {name}",
        category="other",
        mcc=mcc,
    )


def extend_money(bank: MemoryBank) -> MemoryBank:
    """Добавить данные «Деньги под контролем» основному клиенту. Строки выписки клиента не меняются:
    покупки по карте лежат отдельно и участвуют только в отчётах — прежние суммы тестов остаются теми же."""
    today = bank.clock.today()
    main = bank.clients.get("cl_main")
    store: dict[str, MoneyData] = {}
    if main is not None:
        acc = "acc_byn" if "acc_byn" in main.accounts else next(iter(main.accounts))
        rows: list[Transaction] = []
        month = ml.add_months(ml.month_start(today), -7)
        n = 0
        while month <= today:
            n += 1
            for i, (day, amount, name, mcc) in enumerate(CARD_MONTH):
                when = month.replace(day=day)
                if when > today:
                    continue
                value = ml.q(D(amount) + D(n % 4) * D("3.10") + (D("60.00") if mcc == "5541" and n >= 7 else Z))
                rows.append(_card_row(f"tx_card_{n}_{i}", acc, when, value, name, mcc))
            if n in TRIPS and month.replace(day=10) <= today:
                amount, name, mcc = TRIPS[n]
                rows.append(_card_row(f"tx_trip_{n}", acc, month.replace(day=10), D(amount), name, mcc))
            month = ml.add_months(month, 1)
        opened = ml.add_months(today.replace(day=10), -16)
        loan = money_reports.LoanState(
            id="loan_0001", title="Кредит на пополнение оборотных средств", contract="КР-118/25", account_id=acc,
            principal=D("12000.00"), rate=D("16"), term_months=24, opened_at=opened,
            first_due=ml.add_months(opened.replace(day=15), 1), min_early=D("500.00"), paid=0, early=[],
            status="active", overdue=False,
        )  # fmt: skip
        loan.paid = sum(1 for r in money_reports.loan_rows(loan) if r.due <= today)
        payments = {ml.month_key(ml.add_months(today, -k)): 8 for k in range(4)}
        store["cl_main"] = MoneyData(card_rows=rows, loans=[loan], other_bank_payments=payments)
    bank.money = store  # type: ignore[attr-defined]
    return bank


# Банк в памяти описывает только то, чего в нём нет: подключённого овердрафта. Остальное — «как у всех».
MEMORY_CAPS = BankCapabilities(
    features=[
        BankFeature(key="overdraft", title="Овердрафт к счёту", genitive="подключённого овердрафта", available=False,
                    note="Овердрафт в этом банке подключают по заявке.", instead=["credit_request"],
                    offer="овердрафт к счёту", ask="Сколько у меня по овердрафту?"),
        BankFeature(key="credit_request", title="Заявка на кредит и овердрафт", genitive="кредитов",
                    offer="заявка на овердрафт", ask="Какой овердрафт мне доступен?"),
    ]
)  # fmt: skip


class MemoryGatewayMoney(MemoryGatewayWave2):
    """Банк в памяти: те же отчёты тем же общим кодом, что и в банке А."""

    async def get_capabilities(self) -> BankCapabilities:
        return MEMORY_CAPS

    async def get_overdraft(self) -> Overdraft:
        raise BankError(BankErrorCode.NOT_FOUND, "В этом банке овердрафта к счёту нет",
                        details={"entity": "product", "feature": "overdraft", "reason": "not_in_bank"})  # fmt: skip

    def _money(self, method: str) -> tuple[Any, MoneyData]:
        client = self._client(method)
        store: dict[str, MoneyData] = getattr(self.bank, "money", {})
        return client, store.get(client.profile.id) or MoneyData()

    def _main_account(self, client: Any) -> str:
        for acc_id, acc in client.accounts.items():
            if acc.kind == "current" and acc.currency == Currency.BYN:
                return acc_id
        raise BankError(BankErrorCode.NOT_FOUND, "Нет расчётного счёта", details={"entity": "account"})

    def _rows(self, client: Any, data: MoneyData, account_id: str) -> list[Transaction]:
        own = [t for t in client.transactions if t.account_id == account_id]
        return sorted([*own, *(t for t in data.card_rows if t.account_id == account_id)], key=lambda t: t.booked_at)

    @staticmethod
    def _period(date_from: date, date_to: date) -> None:
        if date_from > date_to:
            raise BankError(BankErrorCode.INVALID_REQUISITES, "Начало периода позже конца", field="date_from",
                            details={"reason": "format"})  # fmt: skip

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
    ) -> StatementReport:
        client, data = self._money("get_statement_report")
        self._period(date_from, date_to)
        if account_id not in client.accounts:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        acc, bal = client.accounts[account_id], client.balances[account_id]
        rows = self._rows(client, data, account_id)
        own = [t for t in client.transactions if t.account_id == account_id]

        def signed(t: Transaction) -> Decimal:
            return t.amount if t.direction == "credit" else -t.amount

        # остатки — по строкам самого счёта; покупки по карте в памяти лежат отдельно и остаток не двигают
        closing = ml.q(bal.balance - sum((signed(t) for t in own if t.booked_at.date() > date_to), Z))
        inside = sum((signed(t) for t in rows if date_from <= t.booked_at.date() <= date_to), Z)
        digest = hashlib.sha256(f"{account_id}|{date_from}|{date_to}|{word}|{direction}".encode()).hexdigest()
        return money_reports.statement_report(
            number=f"В-{self.bank.clock.today():%Y%m%d}-{digest[:6].upper()}",
            account_id=account_id,
            iban=acc.iban,
            currency=acc.currency,
            owner_name=client.profile.name,
            owner_unp=client.profile.unp,
            bank_name=self.bank.name,
            date_from=date_from,
            date_to=date_to,
            rows=rows,
            opening_balance=ml.q(closing - inside),
            closing_balance=closing,
            generated_at=self.bank.clock.now(),
            word=word,
            direction=direction,
            amount_min=amount_min,
            amount_max=amount_max,
        )

    async def get_spending_report(self, date_from: date, date_to: date, group_by: str = "category") -> SpendingReport:
        client, data = self._money("get_spending_report")
        self._period(date_from, date_to)
        rows = self._rows(client, data, self._main_account(client))
        return money_reports.spending_report(rows, date_from, date_to, group_by)

    async def get_spending_trends(self, month: date | None = None) -> TrendReport:
        client, data = self._money("get_spending_trends")
        month = month or money_reports.last_full_month(self.bank.clock.today())
        rows = self._rows(client, data, self._main_account(client))
        return money_reports.trend_report(rows, ml.month_start(month))

    async def get_monthly_flows(self, date_from: date, date_to: date) -> MonthlyReport:
        client, data = self._money("get_monthly_flows")
        self._period(date_from, date_to)
        return money_reports.monthly_report(self._rows(client, data, self._main_account(client)), date_from, date_to)

    async def list_loans(self) -> list[Loan]:
        _, data = self._money("list_loans")
        return [money_reports.loan_view(x) for x in data.loans]

    def _loan(self, method: str, loan_id: str) -> money_reports.LoanState:
        _, data = self._money(method)
        loan = next((x for x in data.loans if x.id == loan_id), None)
        if loan is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Кредит не найден", details={"entity": "loan"})
        return loan

    async def preview_early_repayment(self, loan_id: str, amount: Decimal, mode: str) -> EarlyRepaymentPreview:
        return money_reports.early_preview(self._loan("preview_early_repayment", loan_id), ml.q(amount), mode)

    async def quote_full_repayment(self, loan_id: str) -> FullRepaymentQuote:
        return money_reports.full_quote(self._loan("quote_full_repayment", loan_id), self.bank.clock.today())

    async def list_card_products(self) -> list[CardProduct]:
        self._client("list_card_products")
        return self._copy(CARD_PRODUCTS)

    async def get_cashback_report(self, months: int = 6) -> CashbackReport:
        client, data = self._money("get_cashback_report")
        rows = self._rows(client, data, self._main_account(client))
        return money_reports.cashback_report(rows, CARD_PRODUCTS, self.bank.clock.today(), months)

    def _plans(self, data: MoneyData) -> list[TariffPlanInfo]:
        return [
            TariffPlanInfo(id=i, title=title, monthly_fee=fee, payment_fee=pay, free_payments=free, cash_percent=cash,
                           current=i == data.plan_id)
            for i, title, fee, pay, free, cash in TARIFF_PLANS
        ]  # fmt: skip

    async def list_tariff_plans(self) -> list[TariffPlanInfo]:
        return self._plans(self._money("list_tariff_plans")[1])

    async def get_savings_report(self) -> SavingsReport:
        client, data = self._money("get_savings_report")
        acc = self._main_account(client)
        offers = [o for o in getattr(self.bank, "deposit_offers", []) if o.currency == Currency.BYN]
        best = max(offers, key=lambda o: o.rate_percent, default=None)
        return money_reports.savings_report(
            rows=self._rows(client, data, acc),
            today=self.bank.clock.today(),
            plans=self._plans(data),
            products=CARD_PRODUCTS,
            balance_now=client.balances[acc].balance,
            deposit_rate=best.rate_percent if best else None,
            deposit_title=best.title if best else "",
            deposit_id=best.id if best else None,
            deposit_min=best.min_amount if best else Z,
            other_bank_payments=data.other_bank_payments,
        )

    # --- черновики: банк дополняет документ своими числами, как банк А --------------------------------------------
    async def create_document(self, draft: DocumentDraftInput, *, idempotency_key: str) -> Document:
        extra: dict[str, Any] = {}
        if draft.type == "loan_repayment":
            draft, extra = self._prepare_loan(draft)
        elif draft.type == "request":
            extra = self._prepare_request(draft)
        doc = await super().create_document(draft, idempotency_key=idempotency_key)
        if not extra:
            return doc
        # Числа банка (экономия, новый график, плата) дописываются в сам документ и входят в его отпечаток.
        client = self._client("create_document")
        stored = client.documents[doc.id]
        stored.details = {**stored.details, **extra}
        if "fee" in extra:
            stored.fee = D(str(extra["fee"]))
        stored.confirmation = confirmation_for(stored.type, stored.details)
        self.bank.finalize(client, stored)
        return self._copy(stored)

    def _prepare_loan(self, draft: DocumentDraftInput) -> tuple[DocumentDraftInput, dict[str, Any]]:
        client, _ = self._money("create_document")
        loan = self._loan("create_document", str(draft.details.get("loan_id", "")))
        mode = draft.details.get("mode")
        today = self.bank.clock.today()
        if mode == "full":
            quote = money_reports.full_quote(loan, today)
            if draft.amount is not None and ml.q(draft.amount) != quote.amount:
                raise BankError(BankErrorCode.INVALID_REQUISITES, "Сумма полного погашения другая", field="amount",
                                details={"reason": "full_amount", "amount": f"{quote.amount:.2f}"})  # fmt: skip
            amount = quote.amount
            extra = {"contract": loan.contract, "balance": f"{quote.balance:.2f}", "interest": f"{quote.interest:.2f}"}
        else:
            if draft.amount is None:
                raise BankError(BankErrorCode.INVALID_REQUISITES, "Не указана сумма", field="amount",
                                details={"reason": "format"})  # fmt: skip
            amount = ml.q(draft.amount)
            pv = money_reports.early_preview(loan, amount, str(mode))
            extra = {
                "contract": loan.contract,
                "saved": f"{pv.saved:.2f}",
                "payment_before": f"{pv.payment_before:.2f}",
                "payment_after": f"{pv.payment_after:.2f}",
                "last_due_before": pv.last_due_before.isoformat(),
                "last_due_after": pv.last_due_after.isoformat(),
                "balance_after": f"{pv.balance_after:.2f}",
            }
        account = draft.from_account_id or loan.account_id
        available = client.balances[account].available if account in client.balances else Z
        if available < amount:
            lack = {"available": f"{available:.2f}", "required": f"{amount:.2f}", "fee": "0.00"}
            raise BankError(BankErrorCode.INSUFFICIENT_FUNDS, "Недостаточно средств", details=lack)
        return draft.model_copy(update={"amount": amount, "from_account_id": account}), extra

    def _prepare_request(self, draft: DocumentDraftInput) -> dict[str, Any]:
        client, data = self._money("create_document")
        details = draft.details
        kind = details.get("kind")
        if kind == "card_order":
            product = next((p for p in CARD_PRODUCTS if p.id == details.get("product_id")), None)
            if product is None:
                raise BankError(
                    BankErrorCode.NOT_FOUND, "Нет такой карты в каталоге", details={"entity": "card_product"}
                )
            return {"title": product.title}
        if kind == "tariff_change":
            plan = next((p for p in self._plans(data) if p.id == details.get("plan_id")), None)
            if plan is None:
                raise BankError(BankErrorCode.NOT_FOUND, "Нет такого пакета услуг", details={"entity": "tariff_plan"})
            if plan.current:
                raise BankError(BankErrorCode.INVALID_REQUISITES, "Этот пакет услуг уже подключён",
                                field="details.plan_id", details={"reason": "state"})  # fmt: skip
            return {"title": plan.title, "monthly_fee": f"{plan.monthly_fee:.2f}"}
        if kind in PAID_CERTIFICATES:
            account = details.get("account_id") or self._main_account(client)
            if account not in client.accounts:
                raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
            return {
                "account_id": account,
                "language": details.get("language") or "ru",
                "as_of": details.get("as_of") or self.bank.clock.today().isoformat(),
                "fee": f"{CERTIFICATE_FEE:.2f}",
            }
        return {}

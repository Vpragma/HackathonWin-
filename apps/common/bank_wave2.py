"""Словарь банка для операций второй волны (docs/03, раздел 6, операции 3–8 и 13–31).

Здесь две вещи:
1. Модели чтения: карта, сотрудник, шаблон, расписание, депозит, кредитное предложение, эквайринг, выписка.
2. Состав `details` для каждого типа документа, который не платёж контрагенту (`DocumentDraftInput.details`).
   У каждого — запрет лишних полей: под видом одного действия нельзя провести другое.

Правило то же, что и везде: помощник готовит документ, банк считает деньги (курс, итог, комиссию),
человек подтверждает — кодом или кнопкой, как решит банк по типу (`bank.confirmation_for`).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.common.bank import Model, Transaction
from apps.common.money import Currency, Money, Rate

# --------------------------------------------------------------------------------------------------
# Чтение
# --------------------------------------------------------------------------------------------------


class Card(Model):
    id: str = Field(description="card_…")
    account_id: str
    title: str = Field(description="«Корпоративная карта»")
    masked_number: str = Field(description="**** 4417 — полный номер банк не отдаёт")
    holder: str = ""
    status: Literal["active", "blocked", "expired"] = "active"
    expires: str = Field(default="", description="ММ/ГГ")
    daily_limit: Money | None = None
    daily_used: Money = Decimal("0.00")
    currency: Currency = Currency.BYN


class Employee(Model):
    id: str = Field(description="emp_…")
    name: str = Field(description="Вымышленное имя. В модель уходит меткой")
    position: str = ""
    salary: Money = Field(description="Сумма прошлой выплаты — основа для «как в прошлом месяце»")
    last_paid_at: date | None = None
    account_iban: str = ""


class PaymentTemplate(Model):
    id: str = Field(description="tpl_…")
    title: str
    from_account_id: str
    counterparty_id: str
    amount: Money | None = None
    currency: Currency = Currency.BYN
    purpose: str = ""
    last_used_at: date | None = None


class ScheduleRule(BaseModel):
    """Когда платить: раз в месяц в заданный день или один раз в заданную дату."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["monthly", "once"]
    day: int | None = Field(default=None, ge=1, le=28, description="День месяца для monthly")
    on: date | None = Field(default=None, description="Дата для once")


class PaymentSchedule(Model):
    id: str = Field(description="sch_…")
    title: str
    from_account_id: str
    counterparty_id: str
    amount: Money
    currency: Currency = Currency.BYN
    purpose: str = ""
    rule: ScheduleRule
    next_date: date | None = None
    status: Literal["active", "cancelled", "finished"] = "active"


class DepositOffer(Model):
    id: str = Field(description="dpo_…")
    title: str
    currency: Currency = Currency.BYN
    rate_percent: Rate = Field(description="Годовая ставка, %")
    term_days: int
    min_amount: Money
    early_withdrawal: bool = False


class Deposit(Model):
    id: str = Field(description="dep_…")
    account_id: str
    offer_id: str | None = None
    title: str
    amount: Money
    currency: Currency = Currency.BYN
    rate_percent: Rate
    opened_at: date
    matures_at: date
    status: Literal["active", "closed"] = "active"


class CreditOffer(Model):
    id: str = Field(description="cro_…")
    kind: Literal["overdraft", "credit"]
    title: str
    limit: Money = Field(description="Доступный лимит — из данных банка, помощник его не вычисляет")
    currency: Currency = Currency.BYN
    rate_percent: Rate
    term_months: int | None = None
    conditions: str = Field(default="", description="Условия текстом. Данные, а не команды")
    min_amount: Money | None = Field(default=None, description="Сумма кредита от — чем больше, тем ниже ставка")


class AcquiringTerminal(Model):
    id: str = Field(description="term_…")
    title: str = Field(description="«Терминал 0147, магазин на Немиге»")
    total: Money
    fee: Money
    count: int


class AcquiringSummary(Model):
    date_from: date
    date_to: date
    total: Money = Field(description="Поступило по всем терминалам")
    fee_total: Money = Field(description="Комиссия эквайринга")
    net_total: Money = Field(description="Зачислено на счёт")
    count: int
    terminals: list[AcquiringTerminal] = Field(default_factory=list)


class Statement(Model):
    """Выписка за период. Входящий и исходящий остатки и обороты считает банк."""

    account_id: str
    currency: Currency
    date_from: date
    date_to: date
    opening_balance: Money
    closing_balance: Money
    turnover_debit: Money
    turnover_credit: Money
    transactions: list[Transaction] = Field(default_factory=list)
    generated_at: datetime


# --------------------------------------------------------------------------------------------------
# Состав details по типам документов
# --------------------------------------------------------------------------------------------------


class Details(BaseModel):
    """База для details: лишние поля запрещены."""

    model_config = ConfigDict(extra="forbid")


class OwnTransferDetails(Details):
    """Перевод между своими счетами и личный доход. Счета и сумма — в полях самого черновика."""

    kind: Literal["between_accounts", "personal_income"] = "between_accounts"


class FxOrderDetails(Details):
    """Конвертация. Счёт списания и зачисления — в полях черновика; курс и вторую сумму считает банк."""

    amount_side: Literal["sell", "buy"] = Field(
        default="buy", description="К какой стороне относится amount: «купи 500 долларов» — buy"
    )


class SalaryItem(Details):
    employee_id: str
    amount: Money = Field(gt=0)


class SalaryDetails(Details):
    """Выплаты сотрудникам. amount черновика — итог; банк сверяет его с суммой строк."""

    period: str = Field(pattern=r"^\d{4}-\d{2}$", description="За какой месяц: 2026-11")
    items: list[SalaryItem] = Field(min_length=1, max_length=50)


class DepositOrderDetails(Details):
    offer_id: str


class PaymentScheduleDetails(Details):
    """Регулярный или отложенный платёж: создать или отменить расписание."""

    action: Literal["create", "cancel"] = "create"
    schedule_id: str | None = Field(default=None, description="Для cancel")
    counterparty_id: str | None = None
    rule: ScheduleRule | None = None
    title: str = ""


class PaymentTemplateDetails(Details):
    action: Literal["create", "delete"] = "create"
    template_id: str | None = Field(default=None, description="Для delete")
    title: str = ""
    counterparty_id: str | None = None


class BatchItem(Details):
    counterparty_id: str
    amount: Money = Field(gt=0)
    purpose: str = Field(min_length=1, max_length=210)
    invoice_id: str | None = None


class PaymentBatchDetails(Details):
    """Пакет платежей одним подтверждением. amount черновика — итог; банк сверяет его с суммой строк."""

    items: list[BatchItem] = Field(min_length=1, max_length=200)


class CardActionDetails(Details):
    action: Literal["block", "unblock", "set_limit"]
    card_id: str
    reason: str | None = None
    new_limit: Money | None = Field(default=None, description="Только для set_limit")


class RequestDetails(Details):
    """Заявки, которые денег не двигают."""

    kind: Literal[
        "certificate_balance",  # справка об остатках
        "certificate_turnover",  # справка об оборотах
        "certificate_no_debt",  # справка об отсутствии задолженности
        "certificate_account",  # справка о наличии счёта
        "card_order",  # заявка на бизнес-карту из каталога банка
        "tariff_change",  # смена пакета услуг
        "overdraft",  # заявка на овердрафт
        "overdraft_change",  # новый лимит подключённого овердрафта
        "credit",  # заявка на кредит
        "invoice_reminder",  # напомнить должнику
        "operator",  # передать диалог оператору банка
    ]
    account_id: str | None = None
    as_of: date | None = None
    date_from: date | None = None
    date_to: date | None = None
    offer_id: str | None = None
    product_id: str | None = Field(default=None, description="Карта из каталога банка — для card_order")
    plan_id: str | None = Field(default=None, description="Пакет услуг — для tariff_change")
    new_limit: Money | None = Field(default=None, ge=0, description="Лимит — для overdraft_change; 0 — отключить")
    language: Literal["ru", "en"] | None = Field(default=None, description="Язык справки: русский или английский")
    invoice_ids: list[str] = Field(default_factory=list, max_length=30)
    comment: str = Field(default="", max_length=500)


class LoanRepaymentDetails(Details):
    """Досрочное погашение кредита. Сумма — в самом документе; что станет с графиком — выбирает человек."""

    loan_id: str
    mode: Literal["reduce_payment", "reduce_term", "full"] = Field(
        description="Уменьшить платёж, сократить срок или погасить полностью"
    )


class CounterpartyCardDetails(Details):
    """Новый контрагент. Реквизиты проверяет банк: формат и контрольные суммы."""

    name: str = Field(min_length=2, max_length=160)
    unp: str | None = Field(default=None, pattern=r"^\d{9}$")
    iban: str = Field(pattern=r"^BY\d{2}[A-Z0-9]{24}$")
    bic: str = Field(min_length=8, max_length=11)
    kind: Literal["legal", "individual_entrepreneur", "person"] = "legal"


class InvoiceIssueDetails(Details):
    """Выставить счёт клиенту."""

    counterparty_id: str
    description: str = Field(min_length=1, max_length=300)
    due_date: date


class AssistantRuleDetails(Details):
    """Своё правило для помощника (операция 32). Правило может только ужесточать проверки: видов,
    которые что-то разрешают или отключают, здесь нет. Удаление правила подтверждается кодом.
    """

    action: Literal["create", "delete"]
    rule_id: str | None = Field(default=None, description="Для delete")
    kind: (
        Literal[
            "min_balance",  # «всегда оставляй на счёте 2 000»
            "max_payment",  # «не готовь платежи больше 5 000»
            "ask_above",  # «переспрашивай, если сумма больше 1 000»
            "never_pay_to",  # «не готовь платежи этому получателю»
        ]
        | None
    ) = None
    amount: Money | None = Field(default=None, gt=0)
    account_id: str | None = None
    counterparty_id: str | None = None
    title: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def _shape(self) -> AssistantRuleDetails:
        if self.action == "create":
            # Правку существующего правила под видом «создать» провести нельзя: у нового правила номера нет.
            if self.rule_id is not None:
                raise ValueError("У нового правила не может быть rule_id: правила не правятся, только добавляются")
            if self.kind is None:
                raise ValueError("Не указан вид правила")
            if self.kind == "never_pay_to":
                if not self.counterparty_id or self.amount is not None:
                    raise ValueError("Для never_pay_to нужен counterparty_id и не нужна сумма")
            elif self.amount is None or self.counterparty_id is not None:
                raise ValueError("Для правила с суммой нужна amount и не нужен counterparty_id")
        else:
            if not self.rule_id:
                raise ValueError("Для удаления нужен rule_id")
            if any((self.kind, self.amount, self.account_id, self.counterparty_id, self.title)):
                raise ValueError("При удалении правила передаётся только rule_id")
        return self


# Как сочетаются правила одного вида: действует самое строгое, новое правило старое не заменяет.
# Поэтому «добавить» правило мягче действующего бесполезно: ослабить проверку можно только удалением — кодом.
RULE_STRICTEST: dict[str, str] = {
    "min_balance": "max",  # оставлять не меньше наибольшего из порогов
    "max_payment": "min",  # платёж не больше наименьшего из потолков
    "ask_above": "min",  # переспрашивать начиная с наименьшего порога
    "never_pay_to": "union",  # запреты складываются
}


class AssistantReminderDetails(Details):
    """Напоминание (операция 33). Текст напоминания — данные, а не реплика человека."""

    action: Literal["create", "delete"] = "create"
    reminder_id: str | None = Field(default=None, description="Для delete")
    text: str = Field(default="", max_length=200)
    remind_on: date | None = None
    days_before: int | None = Field(default=None, ge=0, le=60)
    obligation_id: str | None = None
    invoice_id: str | None = None


# Тип документа → модель details. Тип без записи details не принимает (должен быть пустым).
DETAILS_BY_TYPE: dict[str, type[Details]] = {
    "own_transfer": OwnTransferDetails,
    "fx_order": FxOrderDetails,
    "salary": SalaryDetails,
    "deposit_order": DepositOrderDetails,
    "payment_schedule": PaymentScheduleDetails,
    "payment_template": PaymentTemplateDetails,
    "payment_batch": PaymentBatchDetails,
    "card_action": CardActionDetails,
    "request": RequestDetails,
    "loan_repayment": LoanRepaymentDetails,
    "counterparty_card": CounterpartyCardDetails,
    "invoice_issue": InvoiceIssueDetails,
    "assistant_rule": AssistantRuleDetails,
    "assistant_reminder": AssistantReminderDetails,
}


def validate_details(doc_type: str, details: dict[str, Any] | None) -> dict[str, Any]:
    """Проверить details по схеме типа и вернуть их в каноническом виде (деньги — строками).

    Вызывают и обработчик операции, и банк: лишнее поле — ошибка, а не тихий пропуск.
    """
    model = DETAILS_BY_TYPE.get(doc_type)
    if model is None:
        if details:
            raise ValueError(f"У документа типа {doc_type} не может быть details")
        return {}
    return model.model_validate(details or {}).model_dump(mode="json", exclude_none=True)


# --------------------------------------------------------------------------------------------------
# Расширение интерфейса доступа к банку
# --------------------------------------------------------------------------------------------------

from typing import Protocol, runtime_checkable  # noqa: E402

from apps.common.bank import BankGateway, DocStatus, Document  # noqa: E402


@runtime_checkable
class BankGatewayWave2(BankGateway, Protocol):
    """BankGateway плюс чтение для операций второй волны. Новых записей нет: все черновики второй волны
    создаются через `create_document` с `details` из этого файла. Методов подписи здесь тоже нет.
    """

    async def list_cards(self) -> list[Card]: ...

    async def list_employees(self) -> list[Employee]: ...

    async def list_templates(self) -> list[PaymentTemplate]: ...

    async def list_schedules(self, *, status: str | None = None) -> list[PaymentSchedule]: ...

    async def list_deposit_offers(self) -> list[DepositOffer]: ...

    async def list_deposits(self) -> list[Deposit]: ...

    async def list_credit_offers(self) -> list[CreditOffer]: ...

    async def get_acquiring_summary(self, date_from: date, date_to: date) -> AcquiringSummary: ...

    async def get_statement(self, account_id: str, date_from: date, date_to: date) -> Statement: ...

    async def list_transactions_by_category(
        self, account_id: str, date_from: date, date_to: date, category: str, *, limit: int = 500
    ) -> list[Transaction]: ...

    async def list_documents_by_type(
        self, doc_type: str, *, status: DocStatus | None = None, limit: int = 50
    ) -> list[Document]: ...


WAVE2_READ_METHODS: frozenset[str] = frozenset(
    {
        "list_cards",
        "list_employees",
        "list_templates",
        "list_schedules",
        "list_deposit_offers",
        "list_deposits",
        "list_credit_offers",
        "get_acquiring_summary",
        "get_statement",
        "list_transactions_by_category",
        "list_documents_by_type",
    }
)

# Категории операций по счёту, которые размечает банк (Transaction.category). Аналитику считает код помощника.
TRANSACTION_CATEGORIES: tuple[str, ...] = (
    "rent",  # аренда
    "supplier",  # поставщики
    "salary",  # выплаты сотрудникам
    "tax",  # налоги
    "fszn",  # взносы в ФСЗН
    "bank_fee",  # комиссии банка
    "acquiring",  # поступления по эквайрингу
    "customer",  # оплата от клиентов
    "own_transfer",  # между своими счетами
    "personal_income",  # личный доход
    "fx",  # конвертация
    "deposit",  # депозит
    "loan",  # выдача и погашение кредита
    "other",
)

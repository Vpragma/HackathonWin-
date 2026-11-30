"""Правила банка: чем один учебный банк отличается от другого (docs/21, часть 2).

Ядро банка (`core.py`) одно. Всё, что у банков разное, — здесь, данными и одной функцией комиссии: название и БИК,
тарифы и способ считать комиссию, пределы, названия и номера документов, обязательные поля платежа, какие продукты
есть. Условий «если банк Б» в ядре нет: ядро спрашивает `core.rules`.

Что банк умеет, он отдаёт сам: `GET /v1/capabilities` (`capabilities` ниже собирает ответ из этих же правил и данных
банка). Помощник узнаёт возможности через переходник и ничего о вариантах не знает.

Названия, карты, пакеты, коды назначения и условия вымышлены; кодификатор — учебный.
"""

# ruff: noqa: E501  — длинные строки: таблицы исходных данных

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from apps.common.money import format_money, q

D = Decimal


@dataclass(frozen=True)
class FeeRule:
    """Комиссия за документ: твёрдая сумма и (или) процент, с наименьшей и наибольшей суммой."""

    code: str
    title: str
    fixed: Decimal = D("0.00")
    percent: Decimal = D("0")
    min_fee: Decimal | None = None
    max_fee: Decimal | None = None

    def fee(self, amount: Decimal) -> Decimal:
        value = q(self.fixed + amount * self.percent / 100)
        if self.min_fee is not None:
            value = max(value, self.min_fee)
        if self.max_fee is not None:
            value = min(value, self.max_fee)
        return q(value)

    def text(self, currency: str = "BYN") -> str:
        """«1,20 BYN», «0,20 % от суммы, от 0,90 до 15,00 BYN», «без комиссии»."""
        return fee_text(self.fixed, self.percent, self.min_fee, self.max_fee, currency)


def fee_text(fixed: Decimal, percent: Decimal, min_fee: Decimal | None, max_fee: Decimal | None,
             currency: str = "BYN") -> str:  # fmt: skip
    parts: list[str] = []
    if fixed > 0:
        parts.append(format_money(fixed, currency))
    if percent > 0:
        parts.append(f"{format(percent.normalize(), 'f').replace('.', ',')} % от суммы")
    if not parts:
        return "без комиссии"
    text = " + ".join(parts)
    if percent > 0 and (min_fee is not None or max_fee is not None):
        low = f", от {format_amount_plain(min_fee)}" if min_fee is not None else ""
        high = f" до {format_money(max_fee, currency)}" if max_fee is not None else f" {currency}" if low else ""
        text += (low or ",") + high
    return text


def format_amount_plain(value: Decimal | None) -> str:
    return f"{value:.2f}".replace(".", ",") if value is not None else ""


@dataclass(frozen=True)
class PurposeCode:
    """Код назначения платежа из учебного кодификатора банка. `words` — по каким словам назначения банк его ставит."""

    code: str
    title: str
    words: tuple[str, ...] = ()


@dataclass(frozen=True)
class Feature:
    """Возможность банка: есть она или нет, как называется и что банк предлагает вместо неё."""

    key: str
    title: str
    genitive: str = ""  # «депозитов» — для фразы «депозитов в этом банке нет»
    available: bool = True
    note: str = ""  # что банк говорит о том, чего у него нет: «Счета и платежи здесь — только в BYN»
    instead: tuple[str, ...] = ()  # какие свои возможности банк предлагает вместо неё
    offer: str = ""  # как предложить её человеку: «овердрафт к счёту»
    ask: str = ""  # готовая просьба: «Сколько у меня по овердрафту?»


FEATURES: tuple[Feature, ...] = (
    Feature("payments", "Платежи", "платежей", offer="платежи в BYN", ask="Что нужно оплатить на этой неделе?"),
    Feature("budget", "Платежи в бюджет", "платежей в бюджет"),
    Feature("invoices", "Счета на оплату", "счетов на оплату"),
    Feature("counterparties", "Получатели", "справочника получателей"),
    Feature("statements", "Выписка", "выписки"),
    Feature("analytics", "Расходы по категориям", "отчётов по расходам", offer="отчёты по расходам",
            ask="Сколько я потратил в этом месяце?"),
    Feature("cards", "Бизнес-карты", "бизнес-карт", offer="карты с возвратом", ask="Какие карты можно оформить?"),
    Feature("tariff_plans", "Пакеты услуг", "пакетов услуг", offer="пакеты услуг", ask="Смени пакет услуг"),
    Feature("salary", "Выплаты сотрудникам", "выплат сотрудникам"),
    Feature("batch", "Пакет платежей", "пакета платежей"),
    Feature("schedules", "Регулярные платежи", "регулярных платежей"),
    Feature("templates", "Шаблоны платежей", "шаблонов платежей"),
    Feature("acquiring", "Эквайринг", "эквайринга"),
    Feature("certificates", "Справки", "справок"),
    Feature("deposits", "Депозиты", "депозитов", offer="депозит", ask="Какие есть депозиты?"),
    Feature("fx", "Валюта", "валюты и курсов", offer="покупка валюты", ask="Какой курс доллара?"),
    Feature("credits", "Кредиты", "кредитов", offer="кредит", ask="Какой кредит мне доступен?"),
    Feature("credit_request", "Заявка на кредит и овердрафт", "кредитов", offer="заявка на овердрафт",
            ask="Какой овердрафт мне доступен?"),
    Feature("overdraft", "Овердрафт к счёту", "подключённого овердрафта", offer="овердрафт к счёту",
            ask="Сколько у меня по овердрафту?"),
    Feature("phone_codes", "Код подписи в Telegram", "кодов подписи в Telegram"),
)  # fmt: skip
# Чем банк отвечает на просьбу о том, чего у него нет: пояснение и что предложить вместо.
Absent = tuple[str, tuple[str, ...]]


@dataclass(frozen=True)
class OverdraftRules:
    """Овердрафт к счёту: платить можно сверх остатка, долг закрывают поступления."""

    rate_percent: Decimal
    max_limit: Decimal
    repay_days: int


@dataclass(frozen=True)
class BankRules:
    """Правила одного банка."""

    key: str
    bic: str
    fees: tuple[FeeRule, ...]
    absent: dict[str, Absent] = field(default_factory=dict)  # чего в банке нет: ключ → (пояснение, что вместо)
    doc_titles: dict[str, str] = field(default_factory=dict)  # пусто — общие названия из texts/
    doc_genitive: dict[str, str] = field(default_factory=dict)  # «черновик платёжной инструкции»
    fee_line: str = "Комиссия банка за платёжное поручение № {number}"
    number_style: str = "plain"  # plain — по порядку; month — год, месяц и порядковый номер в месяце
    number_text: str = "по порядку"
    purpose_codes: tuple[PurposeCode, ...] = ()  # пусто — код назначения не обязателен
    budget_code: PurposeCode | None = None  # платежу в бюджет код ставит сам банк
    plan_fees: bool = False  # комиссия за платёж в другой банк берётся из пакета услуг клиента
    overdraft: OverdraftRules | None = None

    def rule(self, code: str) -> FeeRule:
        return next(r for r in self.fees if r.code == code)

    def fee_for(self, doc_type: str, same_bank: bool, amount: Decimal, *, personal: bool = False,
                urgent: bool = False, plan: Any = None) -> tuple[str, Decimal]:  # fmt: skip
        """Код тарифа и комиссия за документ. Одна функция и для исходных данных, и для работающего банка."""
        code = tariff_code(doc_type, same_bank, personal=personal, urgent=urgent)
        rule = self.rule(code)
        if code == "PAY_OTHER_BANK" and self.plan_fees and plan is not None:
            rule = FeeRule(code, rule.title, plan.payment_fee, plan.payment_percent, plan.payment_min, plan.payment_max)
        return code, rule.fee(amount)

    def next_number(self, numbers: list[int], on: date) -> int:
        """Номер следующего документа клиента: по порядку или «год, месяц, порядковый номер в месяце»."""
        if self.number_style != "month":
            return max(numbers, default=0) + 1
        base = int(f"{on:%y%m}") * 10_000
        return max([n for n in numbers if base < n < base + 10_000], default=base) + 1

    def code_by_key(self, code: str | None) -> PurposeCode | None:
        known = [*self.purpose_codes, *([self.budget_code] if self.budget_code else [])]
        return next((c for c in known if c.code == code), None)

    def guess_code(self, purpose: str) -> str | None:
        """Код назначения, который банк ставит сам (платёж по расписанию): по словам назначения, иначе — последний."""
        low = (purpose or "").lower().replace("ё", "е")
        for code in self.purpose_codes:
            if any(w in low for w in code.words):
                return code.code
        return self.purpose_codes[-1].code if self.purpose_codes else None

    def has(self, feature: str) -> bool:
        return feature not in self.absent


def tariff_code(doc_type: str, same_bank: bool, *, personal: bool = False, urgent: bool = False) -> str:
    if personal:
        return "PERSONAL_INCOME"
    if doc_type == "budget_payment":
        return "PAY_BUDGET"
    if doc_type in {"own_transfer", "deposit_order", "loan_repayment"}:
        return "OWN_TRANSFER"
    if doc_type == "salary":
        return "SALARY"
    if doc_type == "fx_order":
        return "FX"
    if same_bank:
        return "PAY_SAME_BANK"
    return "PAY_URGENT" if urgent else "PAY_OTHER_BANK"


# --- банк А -----------------------------------------------------------------------------------------------------
RULES_A = BankRules(
    key="a",
    bic="XUCBBY2X",
    fees=(
        FeeRule("PAY_SAME_BANK", "Платёж внутри банка"),
        FeeRule("PAY_OTHER_BANK", "Платёж в другой банк", D("1.20")),
        FeeRule("PAY_URGENT", "Срочный платёж в другой банк", D("2.50")),
        FeeRule("PAY_BUDGET", "Платёж в бюджет и ФСЗН"),
        FeeRule("OWN_TRANSFER", "Перевод между своими счетами"),
        FeeRule("PERSONAL_INCOME", "Перевод на личную карту ИП", D("0.00"), D("0.5"), D("1.00"), D("15.00")),
        FeeRule("SALARY", "Зачисление зарплаты по ведомости"),
        FeeRule("FX", "Покупка и продажа валюты — по курсу банка"),
    ),
    absent={"overdraft": ("Овердрафт в этом банке подключают по заявке.", ("credit_request",))},
)

# --- банк Б -----------------------------------------------------------------------------------------------------
PURPOSE_CODES_B = (
    PurposeCode("2101", "Товары и материалы", (
        "товар", "материал", "закуп", "поставк", "препарат", "лекарств", "вакцин", "корм", "расходник", "оборудован",
        "инструмент", "запчаст", "канцтовар", "мебел", "ткан", "накладн", "партия", "продукц", "бинт", "шприц",
        "медикамент", "ошейник", "переноск", "стройматериал", "бумаг", "картридж", "техник",
    )),
    PurposeCode("2203", "Услуги и работы", (
        "услуг", "работ", "ремонт", "обслуживан", "бухгалтер", "доставк", "перевозк", "утилизац", "анализ",
        "исследован", "консультац", "обучен", "курс", "реклам", "уборк", "монтаж", "настройк", "лаборатор", "юридич",
        "сопровожден", "вывоз", "дизайн", "продвижен", "охран",
    )),
    PurposeCode("2305", "Аренда", ("аренд", "арэнд", "помещени", "кабинет", "найм", "наем")),
    PurposeCode("2407", "Связь и коммунальные платежи", (
        "связь", "связи", "интернет", "телефон", "мобильн", "хостинг", "коммунал", "отоплен", "электроэнерг", "свет",
        "вода", "воду", "тепло", "газ", "жку",
    )),
    PurposeCode("2609", "Прочие платежи", ("прочее", "прочие", "возврат", "взнос", "благотворит", "перевод")),
)  # fmt: skip

RULES_B = BankRules(
    key="b",
    bic="XBRMBY2X",
    fees=(
        FeeRule("PAY_SAME_BANK", "Платёж внутри банка", D("0.30")),
        FeeRule("PAY_OTHER_BANK", "Платёж в другой банк", D("0.00"), D("0.20"), D("0.90"), D("15.00")),
        FeeRule("PAY_URGENT", "Срочный платёж в другой банк", D("0.00"), D("0.50"), D("3.00"), D("40.00")),
        FeeRule("PAY_BUDGET", "Инструкция в бюджет и ФСЗН"),
        FeeRule("OWN_TRANSFER", "Внутренний перевод"),
        FeeRule("PERSONAL_INCOME", "Перевод на личную карту ИП", D("1.50")),
        FeeRule("SALARY", "Зарплатный реестр", D("0.00"), D("0.10"), D("1.00"), D("30.00")),
        FeeRule("FX", "Валюта — банк не работает с валютой"),
    ),
    absent={
        "deposits": ("Свободные деньги остаются на счёте и доступны в любой день.", ("cards", "tariff_plans")),
        "fx": ("Счета и платежи здесь — только в BYN.", ("payments",)),
        "credits": ("Вместо кредита — овердрафт к счёту: платить можно сверх остатка.", ("overdraft",)),
        "credit_request": ("Вместо кредита — овердрафт к счёту: платить можно сверх остатка.", ("overdraft",)),
        "phone_codes": ("Коды подписи приходят только в окно «телефон» этого банка.", ()),
    },
    doc_titles={
        "payment_order": "Платёжная инструкция",
        "budget_payment": "Инструкция в бюджет",
        "own_transfer": "Внутренний перевод",
        "salary": "Зарплатный реестр",
        "payment_batch": "Сводная инструкция",
        "payment_schedule": "Постоянная инструкция",
        "payment_template": "Образец платежа",
        "card_action": "Распоряжение по карте",
        "request": "Обращение в банк",
        "counterparty_card": "Карточка получателя",
        "invoice_issue": "Счёт покупателю",
        "assistant_rule": "Правило для помощника",
        "assistant_reminder": "Напоминание",
    },
    doc_genitive={"payment_order": "платёжной инструкции"},
    fee_line="Комиссия за платёжную инструкцию № {number}",
    number_style="month",
    number_text="год, месяц и порядковый номер",
    purpose_codes=PURPOSE_CODES_B,
    budget_code=PurposeCode("1101", "Налоги, сборы и взносы"),
    plan_fees=True,
    overdraft=OverdraftRules(D("13.9"), D("8000.00"), 30),
)

RULES: dict[str | None, BankRules] = {None: RULES_A, "a": RULES_A, "b": RULES_B}


def rules_of(variant: str | None) -> BankRules:
    try:
        return RULES[variant]
    except KeyError as exc:
        raise ValueError(f"Неизвестный вариант данных: {variant}") from exc


def features(rules: BankRules) -> list[Feature]:
    """Возможности банка: что есть и чего нет; о том, чего нет, — пояснение банка и что он предлагает вместо."""
    out: list[Feature] = []
    for f in FEATURES:
        note, instead = rules.absent.get(f.key, ("", ()))
        out.append(Feature(f.key, f.title, f.genitive, rules.has(f.key), note, instead, f.offer, f.ask))
    return out


# Какая возможность нужна документу: по типу, а заявке — по виду.
FEATURE_BY_TYPE = {
    "deposit_order": "deposits", "fx_order": "fx", "loan_repayment": "credits", "salary": "salary",
    "payment_batch": "batch", "payment_schedule": "schedules", "payment_template": "templates",
    "budget_payment": "budget",
}  # fmt: skip
FEATURE_BY_REQUEST = {
    "overdraft": "credit_request", "credit": "credit_request", "overdraft_change": "overdraft", "card_order": "cards",
    "tariff_change": "tariff_plans", "certificate_balance": "certificates", "certificate_turnover": "certificates",
    "certificate_no_debt": "certificates", "certificate_account": "certificates",
}  # fmt: skip


def feature_of(doc_type: str, details: dict[str, Any] | None = None) -> str | None:
    if doc_type == "request":
        return FEATURE_BY_REQUEST.get(str((details or {}).get("kind") or ""))
    return FEATURE_BY_TYPE.get(doc_type)

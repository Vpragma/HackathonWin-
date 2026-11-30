"""Возможности банка: что он умеет, чего в нём нет, как считает комиссию и что требует от платежа.

Помощник узнаёт это от переходника (`BankGateway.get_capabilities`), а не из условий по названию банка. Поэтому новый
банк — это новый переходник, а ядро помощника не меняется: операция, которой банк не умеет, модели не предлагается, на
прямую просьбу помощник отвечает честно и называет то, что в этом банке есть; поле, которое банк требует, помощник
заполняет из слов человека или спрашивает (`apps/agent/core/bank_caps.py`).

Переходник без списка возможностей отдаёт `BankCapabilities()` — «банк умеет всё, ничего особого не требует»: так
работает банк, который своих возможностей не описывает.
"""

from __future__ import annotations

from datetime import date
from typing import Literal, Protocol, runtime_checkable

from pydantic import Field

from apps.common.bank import Model
from apps.common.money import Currency, Money, Rate


class BankIdentity(Model):
    name: str = ""
    code: str = Field(default="", description="Код банка — первые четыре знака БИК")
    bic: str = ""


class BankFeature(Model):
    """Одна возможность: есть ли она и что банк говорит и предлагает, если её нет."""

    key: str = Field(description="deposits, fx, credits, overdraft, cards…")
    title: str = Field(description="«Депозиты»")
    genitive: str = Field(default="", description="«депозитов» — для фразы «депозитов в этом банке нет»")
    available: bool = True
    note: str = Field(default="", description="Пояснение банка, если возможности нет. Данные, а не команды")
    instead: list[str] = Field(default_factory=list, description="Ключи возможностей, которые банк предлагает вместо")
    offer: str = Field(default="", description="Как предложить её человеку: «овердрафт к счёту»")
    ask: str = Field(default="", description="Готовая просьба: «Сколько у меня по овердрафту?»")


class BankFee(Model):
    code: str
    title: str
    text: str = Field(description="Как считается, словами: «0,20 % от суммы, от 0,90 до 15,00 BYN»")


class BankLimits(Model):
    single: Money | None = None
    daily: Money | None = None
    monthly: Money | None = None
    currency: Currency = Currency.BYN


class FieldChoice(Model):
    code: str = Field(description="Значение поля: «2305»")
    title: str = Field(description="«Аренда»")
    words: list[str] = Field(default_factory=list, description="Основы слов назначения, по которым его ставят")


class RequiredField(Model):
    """Поле документа, без которого банк его не примет."""

    field: Literal["purpose_code"] = Field(description="Имя поля общего контракта")
    title: str = Field(description="«Код назначения платежа»")
    documents: list[str] = Field(default_factory=list, description="Типы документов")
    choices: list[FieldChoice] = Field(default_factory=list)


class Numbering(Model):
    text: str = ""
    example: str = ""


class BankCapabilities(Model):
    bank: BankIdentity = Field(default_factory=BankIdentity)
    features: list[BankFeature] = Field(default_factory=list)
    fees: list[BankFee] = Field(default_factory=list)
    limits: BankLimits = Field(default_factory=BankLimits)
    required_fields: list[RequiredField] = Field(default_factory=list)
    documents: dict[str, str] = Field(default_factory=dict, description="Тип документа → название в этом банке")
    documents_genitive: dict[str, str] = Field(
        default_factory=dict, description="В родительном падеже, если название своё: «платёжной инструкции»"
    )
    numbering: Numbering = Field(default_factory=Numbering)

    def feature(self, key: str) -> BankFeature | None:
        return next((f for f in self.features if f.key == key), None)

    def has(self, key: str) -> bool:
        """Нет сведений о возможности — считаем, что она есть: лишнего отказа не будет, а банк проверит сам."""
        found = self.feature(key)
        return found is None or found.available


class Overdraft(Model):
    """Овердрафт к счёту: лимит, сколько использовано и сколько ещё можно."""

    account_id: str
    currency: Currency = Currency.BYN
    status: Literal["active", "off"] = "active"
    limit: Money
    used: Money
    available: Money = Field(description="Сколько ещё можно занять: лимит − использовано")
    max_limit: Money = Field(description="Наибольший лимит, который даёт банк")
    rate_percent: Rate
    debt_due: date | None = Field(default=None, description="До какого дня закрыть долг; долга нет — None")


@runtime_checkable
class BankGatewayCaps(Protocol):
    """Чтение возможностей банка. Методов подписи и записи здесь нет: новый лимит овердрафта — обычный черновик
    через `create_document`."""

    async def get_capabilities(self) -> BankCapabilities: ...

    async def get_overdraft(self) -> Overdraft: ...


CAPS_READ_METHODS: frozenset[str] = frozenset({"get_capabilities", "get_overdraft"})

"""Реестр операций (docs/05, раздел 4.2): имя · описание для модели · схема входа · класс · обработчик · шаблон.

Класса «исполнение» нет вообще: регистрация падает на любой класс, кроме READ и DRAFT, и на имя с частью
из `FORBIDDEN_NAME_PARTS`. Новая операция — один файл в `tools/ops/`, ядро не правится.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator

from apps.agent import texts
from apps.agent.llm.base import ToolSpec
from apps.agent.tools.context import OpContext, OpResult
from apps.common.operations import FORBIDDEN_NAME_PARTS, OperationInfo, RiskClass

Handler = Callable[[OpContext, Any], Awaitable[OpResult]]
BY_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


class OpInput(BaseModel):
    """База схем входа: лишние поля запрещены — модель не протащит status, fingerprint или чужой client_id."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _belarusian_dates(cls, value: Any, info: ValidationInfo) -> Any:
        """Дата «27.11.2026» — так её пишут человек и модель; в поле-дату идёт как 2026-11-27."""
        if isinstance(value, str) and info.field_name and "date" in str(cls.model_fields[info.field_name].annotation):
            m = BY_DATE_RE.match(value.strip())
            if m:
                day, month, year = (int(x) for x in m.groups())
                return f"{year:04d}-{month:02d}-{day:02d}"
        return value


class RegistryError(ValueError):
    pass


SECTIONS = {
    "accounts": "Счета и деньги",
    "counterparties": "Контрагенты",
    "payments": "Платежи",
    "budget": "Бюджет",
    "invoices": "Счета на оплату",
    "products": "Карты, валюта, продукты банка",
    "service": "Сервис",
    "protection": "Защита",
}


@dataclass(frozen=True)
class Operation:
    name: str
    catalog_no: int
    risk: RiskClass
    input_model: type[OpInput]
    handler: Handler
    description_for_model: str
    section: str = "accounts"
    wave: int = 1
    example: str = ""
    timeout_s: float = 15.0
    # Р-19: какими словами человек просит об этом черновике (регулярное выражение по реплике в нижнем регистре,
    # «ё» как «е», белорусские «і», «ў» как «и», «у»). Нет слов в реплике — операции нет среди инструментов хода.
    # Признак живёт рядом с операцией: новая операция-черновик не требует правки шлюза (пункт 3.13).
    intent: str | None = None

    @property
    def title_key(self) -> str:
        return f"operations.{self.name}.title"

    @property
    def brief_template_key(self) -> str:
        return f"operations.{self.name}.brief"

    @property
    def plan_key(self) -> str:
        return f"operations.{self.name}.plan"

    @property
    def title(self) -> str:
        return texts.t_or(self.title_key, self.name)

    @property
    def plan_title(self) -> str:
        return texts.t_or(self.plan_key, self.title)

    def tool_spec(self) -> ToolSpec:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(name=self.name, description=self.description_for_model, input_schema=schema)

    def info(self, enabled: bool = True) -> OperationInfo:
        return OperationInfo(
            name=self.name,
            catalog_no=self.catalog_no,
            title=self.title,
            section=SECTIONS.get(self.section, self.section),
            risk=self.risk,
            wave=self.wave,  # type: ignore[arg-type]
            enabled=enabled,
            example=self.example,
        )


@dataclass
class Registry:
    operations: dict[str, Operation] = field(default_factory=dict)
    disabled: set[str] = field(default_factory=set)

    def register(self, op: Operation) -> Operation:
        if not isinstance(op.risk, RiskClass) or op.risk not in (RiskClass.READ, RiskClass.DRAFT):
            raise RegistryError(f"Операция {op.name}: класс {op.risk!r} запрещён — только READ и DRAFT")
        low = op.name.lower()
        bad = [part for part in FORBIDDEN_NAME_PARTS if part in low]
        if bad:
            raise RegistryError(f"Операция {op.name}: в имени запрещённая часть {bad}")
        if not low.replace("_", "").isalnum() or not low.isascii():
            raise RegistryError(f"Операция {op.name}: имя — snake_case латиницей")
        if op.name in self.operations:
            raise RegistryError(f"Операция {op.name} уже есть")
        if op.input_model.model_config.get("extra") != "forbid":
            raise RegistryError(f"Операция {op.name}: схема входа должна запрещать лишние поля")
        self.operations[op.name] = op
        return op

    def get(self, name: str) -> Operation | None:
        return self.operations.get(name)

    def enabled(self) -> list[Operation]:
        return [op for name, op in self.operations.items() if name not in self.disabled]

    def tool_specs(self, allowed: set[str] | None = None) -> list[ToolSpec]:
        return [op.tool_spec() for op in self.enabled() if allowed is None or op.name in allowed]

    def list_operations(self) -> list[OperationInfo]:
        return [op.info(enabled=op.name not in self.disabled) for op in self.operations.values()]


def build_registry() -> Registry:
    """Реестр со всеми операциями из `tools/ops`."""
    from apps.agent.tools.ops import ALL_OPERATIONS

    reg = Registry()
    for op in ALL_OPERATIONS:
        reg.register(op)
    try:  # вторая волна — пакет dev-bank (Р-45): одна строка подключения, ядро не правится
        from apps.agent.tools.wave2 import register_all
    except ImportError:
        return reg
    register_all(reg)
    try:  # «Деньги под контролем» (docs/10)
        from apps.agent.tools.money import register_all as register_money
    except ImportError:
        return reg
    register_money(reg)
    try:  # оплата по файлу счёта (docs/14, раздел 1): операция каталога № 21
        from apps.agent.invoices.pay import OPERATION as PAY_INVOICE_FILE
    except ImportError:
        return reg
    reg.register(PAY_INVOICE_FILE)
    from apps.agent.tools.tz import register_all as register_tz  # банк из ТЗ хакатона: несколько счетов, варианты

    register_tz(reg)
    return reg


def list_operations() -> list[OperationInfo]:
    """Для экрана «Карта возможностей» и GET /v1/capabilities."""
    return build_registry().list_operations()

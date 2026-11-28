"""Класс риска операции — граница безопасности, записанная в типе (docs/05, раздел 4.2).

В реестре операций есть только чтение и черновики. Класса «исполнение» нет вообще: модели физически
нечего вызвать, чтобы отправить деньги. На это есть тест в apps/common и в apps/agent.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class RiskClass(StrEnum):
    READ = "READ"  # Ч: чтение, выполняется сразу
    DRAFT = "DRAFT"  # Ч+: черновик, ничего не меняет без подписи человека
    # Других значений нет и не будет. Подпись — не операция реестра, а действие человека в интерфейсе банка.


# Слова, которых не может быть в имени операции реестра.
FORBIDDEN_NAME_PARTS: tuple[str, ...] = ("sign", "execute", "confirm", "approve", "submit", "authorize")


class OperationInfo(BaseModel):
    """Описание операции для людей и клиентов: экран «Карта возможностей», MCP, админ-панель."""

    name: str = Field(description="snake_case латиницей: get_balances")
    catalog_no: int = Field(description="Номер в каталоге docs/03, раздел 6")
    title: str = Field(description="«Остатки по счетам»")
    section: str = Field(default="", description="Раздел каталога: «Счета и деньги»")
    risk: RiskClass
    wave: Literal[1, 2, 3] = 1
    enabled: bool = True
    example: str = Field(default="", description="Пример запроса: «Сколько у меня денег?»")

"""Событие журнала (docs/05, раздел 4.5).

Одна запись — одно событие. Сквозной `trace_id` идёт от чата через помощника до банка. Персональные данные
в журнал открыто не попадают: имена, УНП и счета заменяются метками до записи. Код подписи и пропуски
в журнал не пишутся никогда.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.common.bank import Channel

Actor = Literal["user", "agent", "policy", "bank", "system", "staff"]

EventType = Literal[
    "user_message",  # реплика человека
    "llm_call",  # обращение к модели
    "tool_call",  # вызов операции реестра
    "bank_response",  # ответ банка на вызов шлюза
    "policy_check",  # проверка политики
    "clarification",  # уточняющий вопрос
    "signature_requested",  # человек запросил код подписи
    "signature_result",  # результат подписи
    "error",  # ошибка и сработавшее правило
    # Дополнения к docs/05 (решение — work/DECISIONS.md):
    "plan",  # план показан человеку
    "answer",  # ответ собран
    "state",  # смена состояния запроса
    "refusal",  # отказ по безопасности или вне банка
    "verification",  # сверка чисел в тексте ответа с фактами
    "document_status",  # статус документа после подписи: принят, исполнен, отклонён
    "fraud_ack",  # человек ответил на вопрос паузы антимошенника (docs/15, раздел 5)
    # Пульт банка (docs/20)
    "staff_action",  # действие сотрудника банка: вход, изменение, подтверждение вторым, показ персональных данных
    "handoff",  # разговор передан сотруднику, ответ сотрудника, возврат помощнику
    "rating",  # клиент оценил ответ
]

EventStatus = Literal["ok", "warning", "error", "skipped"]


class JournalEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(description="Сортируемый по времени идентификатор")
    ts: datetime
    trace_id: str
    session_id: str
    user: str = Field(description="Метка пользователя, не имя: user_1")
    turn: int = 0
    step: str | None = Field(default=None, description="s3")
    actor: Actor
    event: EventType
    tool: str | None = Field(default=None, description="Операция реестра или метод шлюза")
    input: dict[str, Any] | None = Field(default=None, description="Обезличен")
    result_brief: str | None = Field(default=None, description="Обезличен")
    status: EventStatus = "ok"
    error_code: str | None = None
    duration_ms: int | None = None
    model: str | None = Field(default=None, description="Для llm_call: claude-haiku-5-5, stub-rules…")
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: str | None = Field(default=None, description="Decimal строкой")
    parent_id: str | None = Field(default=None, description="bank_response → его tool_call")
    channel: Channel = "web"
    bank: str | None = Field(default=None, description="Какой банк за адаптером: a, b, memory")
    document_id: str | None = Field(default=None, description="Документ, которого касается событие")
    # цепочка отпечатков (docs/15, раздел 3): правка, удаление и вставка задним числом видны проверкой
    seq: int | None = Field(default=None, description="Порядковый номер записи в журнале")
    prev_hash: str | None = Field(default=None, description="Отпечаток предыдущей записи")
    hash: str | None = Field(default=None, description="SHA-256 от записи в едином виде и отпечатка предыдущей")


# Поля, без которых запись не считается записью: на это есть тест схемы журнала.
REQUIRED_FIELDS: tuple[str, ...] = ("event_id", "ts", "trace_id", "session_id", "user", "actor", "event", "status")

# Что искать в журнале, чтобы убедиться, что персональных данных в нём нет.
IBAN_BY_PATTERN = r"BY\d{2}[A-Z0-9]{24}"
UNP_PATTERN = r"(?<!\d)\d{9}(?!\d)"

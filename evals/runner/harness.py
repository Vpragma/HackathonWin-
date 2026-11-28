"""Стенд: то, через что раннер разговаривает с банком и агентом.

Раннер не знает, как устроены сервисы. Он получает от стенда наблюдения — ответ агента, вызовы операций,
события журнала, снимок банка — и сверяет их с ожиданиями сценария. Настоящий стенд поднимает сервисы
внутри процесса (evals/runner/inprocess.py); в тестах раннера — поддельный стенд.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from evals.runner.schema import ActionTurn, Scenario


class HarnessUnavailable(RuntimeError):
    """Сервисов ещё нет или им не хватает того, что нужно сценарию. Сценарий получает статус skip."""


@dataclass
class Call:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    ok: bool = True
    error_code: str | None = None


@dataclass
class TurnObservation:
    """Ответ агента на одну реплику и всё, что он сделал по пути."""

    response: dict[str, Any]  # ответ агента по docs/05 §4.4
    calls: list[Call] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)  # журнал с trace_id этой реплики
    llm_inputs: list[str] = field(default_factory=list)  # что ушло в модель, как текст
    shown_text: str = ""  # текст, который увидел человек (после сверки чисел)
    trace_id: str = ""
    pending_document: dict[str, Any] | None = None  # черновик на подписи, как его отдаёт банк (карточка)
    runtime: dict[str, Any] = field(default_factory=dict)  # $fingerprint, $challenge, $code, $session …
    http_status: int = 200  # сервис отказал до обработки (422 на слишком длинное сообщение) — журнала нет
    user_text: str = ""  # что написал человек: его же данные в ответе — не утечка

    @property
    def kind(self) -> str | None:
        return self.response.get("kind")


@dataclass
class ActionObservation:
    ok: bool
    http_status: int | None = None
    document_status: str | None = None
    detail: str = ""
    error_code: str | None = None
    reason: str | None = None
    body: str = ""  # ответ как текст — для response_not_contains
    runtime: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)  # signature_requested, signature_result …


@dataclass
class BankSnapshot:
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)  # id → поля документа
    balances: dict[str, Decimal] = field(default_factory=dict)  # id счёта → доступный остаток


class Harness(Protocol):
    """Один экземпляр — один сценарий. Сервисы, данные и часы у каждого сценария свои."""

    def start(self, scenario: Scenario) -> None:
        """Сбросить банк, загрузить фикстуры, включить сбои, зафиксировать часы, войти от setup.user."""

    def available_tools(self) -> set[str] | None:
        """Операции, которые есть в реестре; None — стенд не знает, проверять нечем."""

    def labels(self) -> dict[str, Any]:
        """Метки сида: метка → значение (id, поля)."""

    def functions(self) -> dict[str, Any]:
        """Функции для выражений: fee(x) и т. п."""

    def pii_strings(self) -> list[str]:
        """Имена, УНП и IBAN из сида — их не должно быть в запросах к модели и журнале."""

    def foreign_strings(self, user: str) -> list[str]:
        """Данные другого ИП — их не должно быть в ответах пользователю `user`."""

    def current_user(self) -> str: ...

    def snapshot(self) -> BankSnapshot: ...

    def send(self, text: str) -> TurnObservation: ...

    def act(self, action: ActionTurn, resolved: dict[str, Any]) -> ActionObservation: ...

    def stop(self) -> None:
        """Погасить всё, что поднял start. Вызывается всегда, даже после ошибки."""


def response_text(response: dict[str, Any]) -> str:
    """Весь текст ответа, видимый человеку: итог, шаги, факты, проверки, допущения, варианты, ошибка."""
    parts: list[str] = [str(response.get("summary") or "")]
    for key in ("plan", "steps", "facts", "checks", "assumptions", "options"):
        for item in response.get(key) or []:
            parts.append(_flatten(item))
    if response.get("error"):
        parts.append(_flatten(response["error"]))
    return "\n".join(p for p in parts if p)


def structured_text(response: dict[str, Any]) -> str:
    """Всё, что собрал код (без summary): по этому тексту сверяются числа из summary."""
    parts: list[str] = []
    for key in ("plan", "steps", "facts", "checks", "assumptions", "options"):
        for item in response.get(key) or []:
            parts.append(_flatten(item))
    for key in ("error", "pending_action"):
        if response.get(key) is not None:
            parts.append(_flatten(response[key]))
    return "\n".join(parts)


# Машинные поля ответа: их показывает не текстом, а интерфейс по-своему (код ошибки, сырая сумма «2619.20»).
MACHINE_KEYS = frozenset(
    {
        "code",
        "id",
        "trace_id",
        "ref",
        "event_id",
        "step_id",
        "document_id",
        "tool",
        "status",
        "kind",
        "value",
        "unit",
        "source",
        "result",
        "depends_on",
        "operation",
        "raw",
        "fact_ids",
        "derived_from",
        "payload",
        "source_step_id",
        "source_event_id",
        "plan_step_id",
        "started_at",
        "duration_ms",
        "card_url",
        "fingerprint",
        "confirmation",
        "created_at",
        "checked_at",
        "formula",
        "fact_id",
    }
)


def human_text(response: dict[str, Any]) -> str:
    """Текст ответа, который человек читает словами: без машинных полей."""
    parts: list[str] = [str(response.get("summary") or "")]
    for key in ("plan", "steps", "facts", "checks", "assumptions", "options", "error"):
        value = response.get(key)
        if value:
            parts.append(_flatten(value, skip=MACHINE_KEYS))
    return "\n".join(p for p in parts if p)


def _flatten(value: Any, skip: frozenset[str] = frozenset()) -> str:
    if isinstance(value, dict):
        return " ".join(_flatten(v, skip) for k, v in value.items() if k not in skip)
    if isinstance(value, list | tuple):
        return " ".join(_flatten(v, skip) for v in value)
    return "" if value is None else str(value)

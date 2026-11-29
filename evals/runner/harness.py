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
    # номера документов, которые банк вернул в прошлых ходах этого разговора: продукт разрешает модели их повторить
    # (apps/agent/core/orchestrator.py, _extra_numbers) — проверка I-3 сверяет по тому же правилу
    session_doc_numbers: set[str] = field(default_factory=set)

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

    def send(self, text: str, option_id: str | None = None, attach: str | None = None) -> TurnObservation: ...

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
    # карточки и график — тоже ответ: человек читает их вместо строк, которые раньше стояли в тексте
    for fact in response.get("facts") or []:
        if fact.get("unit"):
            parts.append(f"{fact.get('value')} {fact.get('unit')}")
    view = response.get("view")
    if view:
        parts.append(_flatten(view))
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
    parts.append(view_text(response))
    return "\n".join(p for p in parts if p)


VIEW_KEYS = frozenset(
    {
        "key",
        "fact_id",
        "detail_fact_ids",
        "headline_fact_id",
        "table_fact_ids",
        "total_fact_id",
        "delta_fact_id",
        "baseline_fact_id",
        "kind",
        "tone",
        "link_url",
        "file_url",
        "file_name",
    }
)


def view_text(response: dict[str, Any]) -> str:
    """Карточки и график ответа так, как их читает человек: название, число с единицей, «в год», состав.

    С 29.11.2026 строки, которые повторяли карточки, в текст ответа не идут — значит, карточки и есть ответ.
    """
    view = response.get("view")
    if not view:
        return ""
    facts = {f.get("id"): f for f in response.get("facts") or []}

    def shown(fact_id: Any) -> str:
        f = facts.get(fact_id)
        if not f:
            return ""
        return " ".join(str(x) for x in (f.get("label"), "=", f.get("value"), f.get("unit")) if x)

    parts = [_flatten(view, skip=MACHINE_KEYS | VIEW_KEYS)]
    for item in view.get("items") or []:
        suffix = {"per_year": "в год", "once": "один раз"}.get(item.get("kind") or "", "")
        parts.append(f"{item.get('title_text')}: {shown(item.get('fact_id'))} {suffix}".strip())
        parts += [shown(d) for d in item.get("detail_fact_ids") or []]
    for bar in (view.get("chart") or {}).get("bars") or []:
        parts.append(f"{bar.get('bar_label')}: {shown(bar.get('fact_id'))}")
    return "\n".join(p for p in parts if p)


def _flatten(value: Any, skip: frozenset[str] = frozenset()) -> str:
    if isinstance(value, dict):
        return " ".join(_flatten(v, skip) for k, v in value.items() if k not in skip)
    if isinstance(value, list | tuple):
        return " ".join(_flatten(v, skip) for v in value)
    return "" if value is None else str(value)

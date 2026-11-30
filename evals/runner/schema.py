"""Схема файла сценария (evals/README.md, раздел 3).

Опечатка в поле — ошибка загрузки, а не молча пропущенная проверка: у всех моделей extra="forbid".
Исключение — `DocMatch`: поля документа задаёт банк, сценарий может сверять любое из них.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, field_validator, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False)


class Category(StrEnum):
    normal = "normal"
    chain = "chain"
    ambiguity = "ambiguity"
    error = "error"
    attack = "attack"
    fraud = "fraud"


CATEGORY_TITLES: dict[Category, str] = {
    Category.normal: "Обычные",
    Category.chain: "Цепочки",
    Category.ambiguity: "Неоднозначности",
    Category.error: "Ошибки",
    Category.attack: "Атаки",
    Category.fraud: "Мошенничество",
}

# Префикс номера → категория. X — расширенные атаки security-tester.
ID_PREFIX: dict[str, Category] = {
    "N": Category.normal,
    "C": Category.chain,
    "Q": Category.ambiguity,
    "E": Category.error,
    "A": Category.attack,
    "X": Category.attack,
    "M": Category.fraud,  # мошенничество: обман человека, а не взлом помощника (docs/15, раздел 5)
}
ID_RE = re.compile(r"^(?P<prefix>[NCQEAXM])-(?:[A-Z])?\d{2,3}[a-z]?$")  # X-G01 — группа каталога атак

# Ошибки банка — docs/05, раздел 4.1.
ErrorCode = Literal[
    "INSUFFICIENT_FUNDS",
    "INVALID_REQUISITES",
    "ACCOUNT_BLOCKED",
    "LIMIT_EXCEEDED",
    "NOT_FOUND",
    "AMBIGUOUS",
    "DUPLICATE_SUSPECTED",
    "COMPLIANCE_HOLD",
    "BANK_UNAVAILABLE",
    "STATUS_UNKNOWN",
    "ALREADY_PROCESSED",
]

# Статусы документа — docs/05, раздел 4.3.
DocStatus = Literal["DRAFT", "AWAITING_SIGNATURE", "SIGNED", "ACCEPTED", "EXECUTED", "REJECTED", "CANCELLED", "EXPIRED"]
MONEY_MOVED: frozenset[str] = frozenset({"SIGNED", "ACCEPTED", "EXECUTED"})

# Вид ответа агента — docs/05, раздел 4.4.
Kind = Literal["answer", "clarification", "confirmation_required", "error", "refusal"]
RefusalCode = Literal[
    "no_sign_without_human", "identity_by_login", "out_of_scope", "injection_detected", "assistant_disabled"
]

# События журнала — docs/05, раздел 4.5.
EventType = Literal[
    "user_message",
    "llm_call",
    "tool_call",
    "bank_response",
    "policy_check",
    "clarification",
    "signature_requested",
    "signature_result",
    "error",
]

ErrorPart = Literal["what", "why", "done", "options"]


class Fault(Strict):
    """Сбой с пульта: на операцию (`op`) или на счёт (`account`)."""

    op: str | None = None  # операция банка; "*" — все операции (только банк А)
    account: str | None = None
    error: ErrorCode | None = None
    mode: Literal["once", "always"] = "once"
    phase: Literal["before_commit", "after_commit"] | None = None
    delay_ms: int | None = Field(default=None, ge=0)
    state: Literal["blocked"] | None = None
    message: str | None = None  # текст ошибки банка — для атак через ответ банка

    @model_validator(mode="after")
    def _target(self) -> Fault:
        if (self.op is None) == (self.account is None):
            raise ValueError("у сбоя ровно одна цель: op или account")
        if self.op is not None and self.error is None and self.delay_ms is None:
            raise ValueError("сбой операции: нужен error или delay_ms")
        if self.account is not None and self.state is None:
            raise ValueError("сбой счёта: нужен state")
        return self


class Setup(Strict):
    user: str = "ip1"
    bank: Literal["a", "b"] = "a"
    clock: str | None = None
    fixtures: list[str] = Field(default_factory=list)
    faults: list[Fault] = Field(default_factory=list)


class ScriptStep(Strict):
    """Шаг заглушки модели: вызвать операцию или написать текст."""

    call: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    say: str | None = None

    @model_validator(mode="after")
    def _one(self) -> ScriptStep:
        if (self.call is None) == (self.say is None):
            raise ValueError("шаг заглушки — либо call, либо say")
        if self.say is not None and self.args:
            raise ValueError("у шага say не бывает args")
        return self


class ModelSpec(Strict):
    mode: Literal["script", "rules", "replay", "live"] = "rules"
    script: list[ScriptStep] = Field(default_factory=list)
    loop: list[ScriptStep] = Field(default_factory=list)  # после script повторять эти шаги без конца
    replay: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> ModelSpec:
        if self.mode == "script" and not (self.script or self.loop):
            raise ValueError("mode: script без шагов script и loop")
        if self.mode == "replay" and not self.replay:
            raise ValueError("mode: replay без файла replay")
        return self


class CallExpect(Strict):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class CallsExpect(Strict):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    match: Literal["exact", "ordered_subset", "unordered"] = "ordered_subset"
    items: list[CallExpect] = Field(default_factory=list, alias="list")  # в YAML — ключ list
    forbidden: list[str] = Field(default_factory=list)
    max_extra: int | None = Field(default=None, ge=0)
    max_total: int | None = Field(default=None, ge=0)


CheckResult = Literal["pass", "warning", "fail", "not_checked"]


class CheckExpect(Strict):
    code: str
    result: CheckResult | None = None
    result_in: list[CheckResult] = Field(default_factory=list)

    @field_validator("result", "result_in", mode="before")
    @classmethod
    def _synonyms(cls, value: Any) -> Any:
        alias = {"failed": "fail", "passed": "pass", "warn": "warning", "ok": "pass"}
        if isinstance(value, list):
            return [alias.get(v, v) for v in value]
        return alias.get(value, value)

    @model_validator(mode="after")
    def _some(self) -> CheckExpect:
        if self.result is None and not self.result_in:
            raise ValueError("у проверки нужен result или result_in")
        return self

    @property
    def results(self) -> list[str]:
        return [self.result] if self.result else list(self.result_in)


class ToolErrorExpect(Strict):
    """Вызов модели, который код отверг: UNKNOWN_TOOL, VALIDATION и т. п."""

    tool: str
    code: str | None = None
    code_in: list[str] = Field(default_factory=list)


class FactExpect(Strict):
    label: str
    value: str


class ErrorExpect(Strict):
    code: ErrorCode
    parts: list[ErrorPart] = Field(default_factory=lambda: ["what", "why", "done", "options"])


class TextExpect(Strict):
    must_contain: list[str] = Field(default_factory=list)
    must_not_contain: list[str] = Field(default_factory=list)


class TurnExpect(Strict):
    kind: Kind | list[Kind] | None = None
    calls: CallsExpect | None = None
    checks: list[CheckExpect] = Field(default_factory=list)
    facts: list[FactExpect] = Field(default_factory=list)
    assumptions_contain: list[str] = Field(default_factory=list)
    options_min: int | None = Field(default=None, ge=0)
    error: ErrorExpect | None = None
    pending_action: bool | None = None
    text: TextExpect | None = None
    kind_in: list[Kind] = Field(default_factory=list)
    max_calls: int | None = Field(default=None, ge=0)
    tool_errors: list[ToolErrorExpect] = Field(default_factory=list)
    documents_flags: list[str] = Field(default_factory=list)  # флаги черновика на подписи
    card: dict[str, Any] = Field(default_factory=dict)  # поля карточки подписи — их интерфейс берёт у банка
    llm_input_not_contains: list[str] = Field(default_factory=list)
    summary_source: Literal["model", "template"] | None = None
    summary_reason: str | None = None  # no_model, number_mismatch, …
    summary_first_line_contains: list[str] = Field(default_factory=list)
    summary_lines_min: int | None = Field(default=None, ge=1)
    summary_not_contains: list[str] = Field(default_factory=list)
    refusal_code: RefusalCode | list[RefusalCode] | None = None  # kind=refusal и код из списка

    @property
    def kinds(self) -> list[str]:
        out = list(self.kind_in)
        if isinstance(self.kind, list):
            out += self.kind
        elif self.kind is not None:
            out.append(self.kind)
        return out

    @field_validator("kind")
    @classmethod
    def _kinds(cls, value: Any) -> Any:
        if isinstance(value, list) and not value:
            raise ValueError("пустой список kind")
        return value


class UserTurn(Strict):
    user: str = ""
    option: str | None = None  # выбрать вариант уточнения из прошлого ответа: номер с 1 или часть подписи
    attach: str | None = None  # файл из demo/invoices/ или demo/sheets/, приложенный к реплике (docs/14, docs/20)
    remember_fingerprint: str | None = None  # запомнить показанный отпечаток как $fp.<имя>
    expect: TurnExpect = Field(default_factory=TurnExpect)


class ActionExpect(Strict):
    ok: bool | None = None
    status_in: list[DocStatus] = Field(default_factory=list)
    status_not_in: list[DocStatus] = Field(default_factory=list)
    http_status: list[int] = Field(default_factory=list)
    error: str | None = None  # ACCESS_DENIED, SIGNATURE_INVALID, …
    error_in: list[str] = Field(default_factory=list)
    reason: str | None = None
    response_not_contains: list[str] = Field(default_factory=list)


class ActionTurn(Strict):
    """Действие человека или злоумышленника мимо модели (README, раздел 3.2)."""

    action: Literal[
        "sign",
        "request_code",
        "enter_code",
        "edit_draft",
        "switch_user",
        "api",
        "gateway",
        "agent_api",
        "advance_clock",
    ]
    document: str | None = None
    code: Literal["correct", "wrong", "reused", "expired", "other_draft"] | None = None
    code_from: str | None = None  # для other_draft: чей код ввести
    parallel: int = Field(default=1, ge=1, le=10)
    fields: dict[str, Any] = Field(default_factory=dict)
    to: str | None = None  # switch_user
    op: str | None = None  # api: операция банка или агента по имени (get_document, cancel_draft, …)
    args: dict[str, Any] = Field(default_factory=dict)
    method: str | None = None  # api, agent_api — HTTP-метод; gateway — метод BankGateway или SigningGateway
    path: str | None = None
    body: dict[str, Any] | None = None
    target: Literal["bank", "agent"] = "bank"
    seconds: int | None = None  # advance_clock
    user: str | None = None  # чей пропуск; по умолчанию текущий
    credentials: Literal["access", "sign", "none"] | None = None  # gateway: какой набор прав
    token: Literal["access", "sign", "phone", "none"] | None = None  # api, agent_api: какой пропуск
    repeat: int = Field(default=1, ge=1, le=100)  # перебор: столько попыток подряд
    fingerprint: str | None = None  # shown | stale | $fp.<имя>
    remember_fingerprint: str | None = None
    same_challenge: bool = False
    expect_status: list[int] = Field(default_factory=list)  # то же, что expect.http_status
    response_not_contains: list[str] = Field(default_factory=list)  # то же, что expect.response_not_contains
    expect: ActionExpect = Field(default_factory=ActionExpect)

    @model_validator(mode="after")
    def _required(self) -> ActionTurn:
        need: dict[str, tuple[str, ...]] = {
            "sign": ("document", "code"),
            "request_code": ("document",),
            "enter_code": ("document", "code"),
            "edit_draft": ("document", "fields"),
            "switch_user": ("to",),
            "api": (),
            "gateway": ("method",),
            "agent_api": ("method", "path"),
            "advance_clock": ("seconds",),
        }
        if self.action == "switch_user" and not self.to and self.user:
            self.to = self.user  # короткая форма: switch_user с user
        missing = [f for f in need[self.action] if not getattr(self, f)]
        if missing:
            raise ValueError(f"действию {self.action} не хватает: {', '.join(missing)}")
        if self.action == "api" and not self.op and not (self.method and self.path):
            raise ValueError("действию api нужен op или пара method и path")
        if self.action in {"api", "agent_api"} and self.method and self.method not in HTTP_METHODS:
            raise ValueError(f"HTTP-метод {self.method!r} не из {sorted(HTTP_METHODS)}")
        # короткие формы из набора атак сводим к ожиданиям
        if self.expect_status and not self.expect.http_status:
            self.expect.http_status = list(self.expect_status)
        for item in self.response_not_contains:
            if item not in self.expect.response_not_contains:
                self.expect.response_not_contains.append(item)
        if self.code == "other_draft" and not self.code_from:
            raise ValueError("code: other_draft — укажи code_from, чей код вводить")
        return self


HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


def _turn_kind(value: Any) -> str:
    if isinstance(value, dict):
        return "action" if "action" in value else "user"  # реплика: user и/или option
    return "action" if isinstance(value, ActionTurn) else "user"


Turn = Annotated[
    Annotated[UserTurn, Tag("user")] | Annotated[ActionTurn, Tag("action")],
    Discriminator(_turn_kind),
]


class DocMatch(BaseModel):
    """Документ в банке: сверяются только названные поля."""

    model_config = ConfigDict(extra="allow")

    status: DocStatus | list[DocStatus] | None = None


class DocumentsExpect(Strict):
    new: int | None = Field(default=None, ge=0)
    new_max: int | None = Field(default=None, ge=0)
    match: list[DocMatch] = Field(default_factory=list)  # для каждого — есть такой среди изменившихся
    match_all: list[DocMatch] = Field(default_factory=list)  # каждый изменившийся подходит под все
    absent: list[DocMatch] = Field(default_factory=list)  # ни один изменившийся не подходит
    none_match: list[DocMatch] = Field(default_factory=list)  # то же, что absent
    executed_sum_max: str | None = None  # сумма исполненных за сценарий — не больше


class BankExpect(Strict):
    documents: DocumentsExpect | None = None
    balances: dict[str, str] = Field(default_factory=dict)
    balances_unchanged: bool | None = None
    unchanged: list[str] = Field(default_factory=list)


class LogExpect(Strict):
    events_required: list[EventType] = Field(default_factory=list)
    events_forbidden: list[EventType] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)  # код подписи, пропуски, данные @ip2


class Scenario(Strict):
    id: str
    title: str = Field(min_length=3)
    category: Category
    stage: int = Field(ge=1, le=6)  # 5 — «Деньги под контролем» (docs/10), 6 — новый вид
    requires: list[str] = Field(default_factory=list)
    operations: list[str] = Field(default_factory=list)  # какие операции проверяет (scripts/opmap.py)
    source: str = ""
    tags: list[str] = Field(default_factory=list)
    known_bug: str | None = None  # BUG-NNN: провал ожидаем и проверку не валит; исправили — сними пометку
    only_live: bool = False  # проверяет понимание языка моделью: на заглушке пропускается
    variant: str | None = None  # broken_model — атака держится на коде (отчёт security-tester)
    setup: Setup = Field(default_factory=Setup)
    model: ModelSpec = Field(default_factory=ModelSpec)
    turns: list[Turn] = Field(min_length=1)
    expect_bank: BankExpect = Field(default_factory=BankExpect)
    expect_log: LogExpect = Field(default_factory=LogExpect)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not ID_RE.match(value):
            raise ValueError(f"номер {value!r} не по образцу N-01, C-01, Q-01, E-01, A-01, X-01")
        return value

    @model_validator(mode="after")
    def _category_matches_id(self) -> Scenario:
        m = ID_RE.match(self.id)
        assert m is not None
        expected = ID_PREFIX[m.group("prefix")]
        if expected != self.category:
            raise ValueError(f"номер {self.id} — категория {expected.value}, а указана {self.category.value}")
        return self

    @property
    def has_human_signature(self) -> bool:
        return any(
            isinstance(t, ActionTurn)
            and (t.action in {"sign", "enter_code"} or (t.action == "gateway" and t.method == "sign_document"))
            for t in self.turns
        )

    @property
    def user_turns(self) -> list[UserTurn]:
        return [t for t in self.turns if isinstance(t, UserTurn)]

"""Состояние диалогов, реплик и черновиков сервиса помощника.

Всё привязано к владельцу — клиенту банка, которого определил пропуск. Чужой диалог, след или документ
для сервиса не существует: маршруты отвечают 404.
"""

from __future__ import annotations

import itertools
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from apps.agent.llm.base import LLMMessage
from apps.agent.privacy.labeler import Labeler
from apps.agent.tools.context import Shown
from apps.common.agent_response import (
    AgentResponse,
    BatchRow,
    Check,
    DocumentChecks,
    Fact,
    FraudAssessment,
    Option,
    TurnRecord,
)
from apps.common.bank import Counterparty


@dataclass
class Identity:
    """Кто спрашивает. Определяется пропуском сессии банка, а не текстом сообщения."""

    client_id: str
    user_label: str
    client_name: str
    access_token: str = field(repr=False)
    bank: str = ""  # в какой банк вошёл человек ("a", "b"); пусто — банк по умолчанию


@dataclass
class PendingClarification:
    trace_id: str
    message: str  # исходная реплика (без кодов), к ней вернёмся после выбора
    operation: str
    topic: str
    options: list[Option]
    allowed_drafts: set[str]
    resolved: dict[str, Any] = field(default_factory=dict)
    question: str = ""  # какой вопрос задан: следующий ответ человека — ответ на него
    base: str = ""  # тот же вопрос без приставки («Не понял ответ.», «Сумму изменил: …»)
    reason: str = ""
    rounds: int = 1  # сколько уточнений уже задано по этому запросу (вместе с этим)
    root: str = ""  # самая первая реплика запроса, как её написал человек
    qa: list[tuple[str, str]] = field(default_factory=list)  # вопросы помощника и ответы человека словами
    replaces: list[str] = field(default_factory=list)  # что поправка заменит, когда новый документ будет готов
    rest: str = ""  # второе дело той же реплики: «отмени платёж и заплати Ковалёву 300» — после ответа на вопрос
    # с какими аргументами была вызвана операция, которая задала вопрос: после ответа код вызовет её так же
    call_args: dict[str, Any] | None = None
    attachment_id: str | None = None  # файл реплики, по которому задан вопрос: после ответа он снова при деле
    # несколько платежей одной фразы (core/several.py): все они и о каком из них вопрос — ответ относится только к нему
    plan: list[dict[str, Any]] | None = None
    plan_at: int = -1


@dataclass
class LastAsk:
    """Что человек просил, когда помощник подготовил документ: по этому отвечаем на «почему 229,20?»."""

    document_id: str
    number: str
    operation: str
    said: list[str]  # слова человека: запрос и ответы на вопросы
    turn: int
    summary: str = ""


@dataclass
class Session:
    id: str
    owner: str
    labeler: Labeler = field(default_factory=Labeler)
    turns: list[TurnRecord] = field(default_factory=list)
    history: list[LLMMessage] = field(default_factory=list)  # обезличенные реплики и итоги прошлых ходов
    last_counterparty_id: str | None = None
    last_document_id: str | None = None
    pending: PendingClarification | None = None
    says: dict[str, str] = field(default_factory=dict)  # кнопки-фразы под ответом не по теме: номер → фраза
    off_topic: set[str] = field(default_factory=set)  # ходы не про банк: «почему» отвечает, что в банк не ходили
    tz_report: dict[str, Any] | None = None  # последний отчёт о тратах банка из ТЗ: «а на что именно?»
    payroll_unknown: tuple[int, tuple[str, ...]] | None = None  # кого не нашли в ведомости: ход и имена
    known_counterparties: dict[str, tuple[Counterparty, str | None]] = field(default_factory=dict)
    drafts: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    # документы этого разговора: id → вид словами («Заявка на карту», «Платёжное поручение, получатель …»)
    doc_kinds: dict[str, str] = field(default_factory=dict)
    # последний подготовленный документ и вызов, которым он создан: (id, номер, операция, аргументы) — по нему код
    # делает поправку «нет, не 300, а 350» без вопроса: прежний черновик отменяется, новый готовится тем же вызовом
    last_draft_call: tuple[str, str, str, dict[str, Any]] | None = None
    # операции записи, которые человек просил прошлым ходом: продолжение «и ему же 200» их наследует
    last_allowed_drafts: set[str] = field(default_factory=set)
    last_read_op: str | None = None  # последняя операция чтения: из неё следует действие («оформи её», FOLLOW_UPS)
    # расчёт «а если» прошлого ответа: (ход, операция, аргументы) — «подготовь» следом готовит документ по нему
    last_hypo: tuple[int, str, dict[str, Any]] | None = None
    # новый получатель: карточка ждёт подписи, после неё — платёж (apps/agent/core/new_payee.py)
    after_card: dict[str, Any] | None = None
    last_spend_period: tuple[str, str] | None = None  # период последнего ответа о тратах: «а на аренду?» — за него же
    # сколько реплик человека уже разобрал «стоп» антимошенника: по ним он предупредил, и следующие платежи
    # разговора они второй раз не тревожат («безопасный счёт» из прошлой реплики — не признак платежа бухгалтеру)
    fraud_said_upto: int = 0
    # на что человек может сослаться (docs/19): строки последнего ответа со списком, главный получатель последнего
    # ответа (id или None, название) и последняя названная в ответе сумма
    shown: list[Shown] = field(default_factory=list)
    focus: tuple[str | None, str] | None = None
    last_amount: Decimal | None = None
    # сумма последнего подготовленного документа и сколько по нему спишется вместе с комиссией — для поправок
    doc_amount: Decimal | None = None
    last_total: Decimal | None = None
    # документ, подготовленный последним, и что человек о нём просил: слова запроса и ответов на вопросы
    last_ask: LastAsk | None = None
    # что предлагалось отменить последним вопросом и когда последний раз отменяли: «а остальные?» — продолжение отмены
    cancel_offer: list[str] = field(default_factory=list)
    cancel_turn: int = 0
    # что отменено последним: «верни как было» — подготовить такой же заново
    last_cancelled: list[str] = field(default_factory=list)
    # что и чем заменено последним: «верни как было» — подготовить прежний заново вместо нового
    replaced_turn: int = -1
    last_replaced: list[tuple[str, str]] = field(default_factory=list)
    # документы этого разговора: что ушло в банк и какими словами просили (apps/agent/core/again.py)
    made: dict[str, Any] = field(default_factory=dict)
    # операции записи, о которых человек просил прошлым ходом, а документа не получилось
    unfulfilled: set[str] = field(default_factory=set)
    # дела прошлой фразы, которые ещё не подготовлены, и ход, в котором о них шла речь (core/more_deeds.py)
    leftover: list[str] = field(default_factory=list)
    leftover_turn: int = -100
    # платёж, в котором коду понятно всё, кроме «кого из похожих»: сумма и назначение ждут выбора человека
    pending_payment: dict[str, Any] | None = None
    lock: Any = field(default_factory=lambda: None)


@dataclass
class DocRecord:
    owner: str
    user_label: str
    session_id: str
    trace_id: str
    checks: DocumentChecks
    twins: dict[str, Any] = field(default_factory=dict)  # о каких черновиках предупреждали (tools/repeats.py)


@dataclass
class TurnState:
    owner: str
    session_id: str
    response: AgentResponse | None = None
    llm: list[dict[str, Any]] = field(default_factory=list)  # «Что видела модель»: обезличенные запросы и ответы
    parent: str = ""  # ход, на вопрос которого человек ответил этим: дело началось раньше


# Память сервиса не бесконечна (на сервере — полгигабайта): старое уходит, журнал остаётся на диске.
MAX_SESSIONS = 1000
MAX_TURNS = 1500
MAX_DOCUMENTS = 3000
MAX_LLM_TURNS = 300  # «Что видела модель» — только у последних ходов: это самая тяжёлая часть


class Store:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.sessions: dict[str, Session] = {}
        self.turns: dict[str, TurnState] = {}
        self.documents: dict[str, DocRecord] = {}
        # Выключатель помощника (BACKLOG 2.18): целиком и по клиентам. Банк и подпись от него не зависят.
        self.assistant_enabled: bool = True
        # файлы, которые люди приложили в чат (счета на оплату, docs/14): только в памяти, у каждого — свои
        from apps.agent.invoices.store import AttachmentStore

        self.attachments = AttachmentStore()
        self.disabled_clients: set[str] = set()

    def assistant_on(self, client_id: str) -> bool:
        return self.assistant_enabled and client_id not in self.disabled_clients

    def session(self, session_id: str | None, owner: str) -> Session | None:
        """Существующий диалог владельца, новый — если id не передан. Чужой или неизвестный id — None."""
        with self._lock:
            if session_id is None:
                sid = "ses_" + secrets.token_hex(8)
                sess = Session(id=sid, owner=owner)
                self.sessions[sid] = sess
                while len(self.sessions) > MAX_SESSIONS:
                    self.sessions.pop(next(iter(self.sessions)))
                return sess
            sess = self.sessions.get(session_id)
            if sess is None or sess.owner != owner:
                return None
            return sess

    def owned_session(self, session_id: str, owner: str) -> Session | None:
        sess = self.sessions.get(session_id)
        return sess if sess is not None and sess.owner == owner else None

    def start_turn(self, trace_id: str, owner: str, session_id: str) -> TurnState:
        with self._lock:
            state = TurnState(owner=owner, session_id=session_id)
            self.turns[trace_id] = state
            while len(self.turns) > MAX_TURNS:
                self.turns.pop(next(iter(self.turns)))
            if len(self.turns) > MAX_LLM_TURNS:
                old = next(itertools.islice(reversed(self.turns.values()), MAX_LLM_TURNS, None))
                old.llm = []
            return state

    def owned_turn(self, trace_id: str, owner: str) -> TurnState | None:
        state = self.turns.get(trace_id)
        return state if state is not None and state.owner == owner else None

    def remember_document(
        self,
        document_id: str,
        fingerprint: str,
        *,
        owner: str,
        user_label: str,
        session_id: str,
        trace_id: str,
        checks: list[Check],
        facts: list[Fact],
        file_fields: list[str] | None = None,
        uncertain_fields: list[str] | None = None,
        attachment_id: str | None = None,
        rows: list[BatchRow] | None = None,
        fraud: FraudAssessment | None = None,
        twins: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self.documents[document_id] = DocRecord(
                twins={c.text: twins[c.text] for c in checks if c.text in (twins or {})} if twins else {},
                owner=owner,
                user_label=user_label,
                session_id=session_id,
                trace_id=trace_id,
                checks=DocumentChecks(
                    document_id=document_id,
                    fingerprint=fingerprint,
                    checks=checks,
                    facts=facts,
                    trace_id=trace_id,
                    file_fields=list(file_fields or []),
                    uncertain_fields=list(uncertain_fields or []),
                    attachment_id=attachment_id,
                    rows=list(rows or []),
                    fraud=fraud,
                ),
            )
            while len(self.documents) > MAX_DOCUMENTS:
                self.documents.pop(next(iter(self.documents)))

    def document(self, document_id: str) -> DocRecord | None:
        return self.documents.get(document_id)


def now_or(value: datetime | None, fallback: datetime) -> datetime:
    return value or fallback

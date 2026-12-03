"""Что получает обработчик операции и что он возвращает.

`OpContext` — только чтение и черновики: шлюз банка с журналом, метки, часы, книга фактов. Модуля подписи,
`SigningGateway` и пропусков здесь нет и взять неоткуда (docs/05, раздел 5; тест в tools/tests).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from apps.agent.gateway.journaled import JournaledGateway
from apps.agent.obs.journal import TraceLog
from apps.agent.privacy.labeler import Labeler
from apps.common.agent_response import Assumption, BatchRow, Check, ErrorInfo, Fact, Option, ResponseView
from apps.common.bank import Document
from apps.common.clock import Clock
from apps.common.money import Currency, format_amount, format_date, format_money, q
from apps.common.settings import Settings


class FactBook:
    """Факты одного запроса. Номера f1, f2… сквозные: на них ссылаются шаги, проверки и текст ответа."""

    def __init__(self) -> None:
        self.facts: list[Fact] = []

    def _add(self, **kwargs: Any) -> Fact:
        fact = Fact(id=f"f{len(self.facts) + 1}", **kwargs)
        self.facts.append(fact)
        return fact

    def money(
        self,
        label: str,
        amount: Decimal,
        currency: Currency | str = Currency.BYN,
        *,
        step: str | None,
        event: str | None,
        source: str = "bank",
        derived_from: list[str] | None = None,
        formula: str | None = None,
    ) -> Fact:
        code = currency.value if isinstance(currency, Currency) else str(currency)
        return self._add(
            label=label,
            value=format_amount(amount),
            raw=f"{q(amount):.2f}",
            unit=code,
            kind="money",
            source=source,
            source_step_id=step,
            source_event_id=event,
            derived_from=derived_from or [],
            formula=formula,
        )

    def date(self, label: str, value: date, *, step: str | None, event: str | None, source: str = "bank") -> Fact:
        return self._add(
            label=label,
            value=format_date(value),
            raw=value.isoformat(),
            kind="date",
            source=source,
            source_step_id=step,
            source_event_id=event,
        )

    def count(self, label: str, n: int, *, step: str | None, event: str | None, source: str = "bank") -> Fact:
        return self._add(
            label=label,
            value=str(n),
            raw=str(n),
            kind="count",
            source=source,
            source_step_id=step,
            source_event_id=event,
        )

    def text(
        self,
        label: str,
        value: str,
        *,
        step: str | None,
        event: str | None,
        source: str = "bank",
        raw: str | None = None,
    ) -> Fact:
        return self._add(
            label=label,
            value=value,
            raw=raw if raw is not None else value,
            kind="text",
            source=source,
            source_step_id=step,
            source_event_id=event,
        )

    def by_id(self, fact_id: str) -> Fact | None:
        for f in self.facts:
            if f.id == fact_id:
                return f
        return None


@dataclass
class Clarification:
    """Уточняющий вопрос. Варианты строит код; выбор человека код подставит сам (`resolve`)."""

    topic: str  # counterparty | amount | account | purpose | period | reference | not_understood
    question: str
    reason: str
    options: list[Option]
    operation: str


@dataclass(frozen=True)
class Shown:
    """Одна строка ответа, на которую человек может сослаться в следующей реплике: «этим ребятам», «вторую»,
    «подключи дорогу» (docs/19). Строки собирает операция, помнит их разговор (`Session.shown`)."""

    kind: str  # counterparty | card_product | plan | deposit | invoice | debtor | transaction | document | obligation
    id: str = ""
    title: str = ""
    counterparty_id: str | None = None
    counterparty_name: str = ""
    amount: Decimal | None = None
    main: bool = False  # об этой строке сам ответ («больше всего платите ООО „Стройдрев“»)
    number: str = ""  # номер документа, если строка — платёж: «более поздний из них — какой у него ID?»


@dataclass
class SessionView:
    """Что операция знает о диалоге: последние упомянутые сущности и выбор человека из уточнения."""

    last_counterparty_id: str | None = None
    last_document_id: str | None = None
    # вместо имени получателя — слово дела («Нужно», «Получатель»): операция спрашивает, прошлого получателя не берёт
    nobody: bool = False
    resolved: dict[str, Any] = field(default_factory=dict)
    # контрагенты, найденные кодом до модели (обезличивание реплики): метка → (контрагент, событие журнала)
    known: dict[str, tuple[Any, str | None]] = field(default_factory=dict)
    # черновики этого диалога: id → (номер, получатель) — чтобы назвать номер, даже когда банк молчит
    drafts: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    # реплика человека этого хода (как он её написал): неоднозначный период и вопрос «сколько» операция видит сама,
    # даже если модель уже пересчитала их в даты (Р-51)
    message: str = ""
    # все реплики человека в этом диалоге, как он их писал (включая текущую): реквизиты нового контрагента
    # берутся только отсюда, а не из аргументов модели (Р-09, атака X-H20)
    human_messages: list[str] = field(default_factory=list)
    # файл, который человек приложил к этой реплике (счёт на оплату, docs/14): Attachment из apps/agent/invoices
    attachment: Any | None = None
    # получатель, на которого человек сослался («этим ребятам», «ему же»): (id, название, слова-ссылка). Имени в
    # реплике нет, модель получает метку, а операция берёт этого получателя, что бы модель ни передала
    reference: tuple[str, str, str] | None = None
    # сумма, часть которой не названа или двояка («полторы тысячи с копейками»): операция спросит, а не угадает
    unsure_amount: Any | None = None
    obligation_hint: str | None = None  # «…и хватит ли потом на подоходный»: «tax» или «fszn»
    # строки прошлого ответа: то, что человек видел
    shown: list[Shown] = field(default_factory=list)
    # операцию зовёт чужая программа: что отменить, она называет сама (apps/agent/tools/ops/cancel_target.py)
    direct: bool = False
    # разговор можно передать сотрудникам банка прямо здесь: документ для этого не нужен
    desk: bool = False
    # документы, подготовленные прошлым ходом; если он один, «отмени» сразу после карточки — о нём
    prepared: list[str] = field(default_factory=list)
    # документы из вариантов вопроса, на который человек ответил словами («оба», «176 и 177»)
    offered: list[str] = field(default_factory=list)
    # отмену просят не приказом: «aside» — рядом с другим делом, «if» — вопросом. Операция спрашивает, а не отменяет
    ask_cancel: str = ""
    # карточка, от которой человек отказался: «убери», «не надо её», «я просто спросил» (apps/agent/core/undo.py)
    refused: str | None = None
    # что предлагалось отменить последним вопросом: «а остальные?» — об этих (список живёт в разговоре)
    cancel_offer: list[str] = field(default_factory=list)
    # что уже отменено этим ходом: второй вызов модели о том же — не ошибка
    cancelled: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)  # номера прежних документов, которые заменил новый
    # документы, которые поправка заменяет новыми: их отменяет код, а не слова просьбы, и только когда новый готов
    replacing: list[str] = field(default_factory=list)
    # чем банк объяснил разницу между остатком и доступным: «overdraft», «held»; None — остатков этим ходом не читали
    funds: set[str] | None = None
    # предупреждения «такой же черновик уже ждёт» и о каких документах они (apps/agent/tools/repeats.py)
    twins: dict[str, Any] = field(default_factory=dict)
    # что банк в этом ходе не дал («invoice» — счета на оплату): платёж готовится, а проверка — «не проверено»
    unchecked: set[str] = field(default_factory=set)

    @property
    def just_prepared(self) -> str | None:
        return self.prepared[0] if len(self.prepared) == 1 else None


@dataclass
class OpResult:
    status: Literal["ok", "clarification", "error"] = "ok"
    brief: str = ""
    fact_ids: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    assumptions: list[Assumption] = field(default_factory=list)
    clarification: Clarification | None = None
    error: ErrorInfo | None = None
    data_for_model: dict[str, Any] = field(default_factory=dict)
    document: Document | None = None  # созданный или затронутый черновик — ждёт подписи
    summary_lines: list[str] = field(default_factory=list)  # строки итога из шаблонов, числа — факты
    summary_key: str | None = None  # шаблон итога для ответа, если эта операция главная
    # Итог этой операции показывается как собран кодом: в строках — суммы и даты, которые пересказ модели
    # может пропустить (платёж по кредиту, цена справки). Модель по-прежнему выбирает операции, но не текст.
    keep_template: bool = False
    view: ResponseView | None = None  # раскладка ответа-чтения: главное число, таблица, итог (Р-48)
    # Строки итога, которые дословно повторяют карточки или график раскладки. Когда раскладка показана
    # (чат в интернет-банке), в текст они не идут: в тексте — ответ на вопрос, подробности — в карточках.
    card_lines: set[str] = field(default_factory=set)
    # Строки ответа, на которые человек может сослаться дальше: получатели, счета, карты, пакеты
    shown: list[Shown] = field(default_factory=list)
    # Документ подготовлен по файлу счёта: какие поля взяты из файла (карточка помечает их «из счёта») и в каких
    # распознавание не уверено (карточка выделяет их, человек смотрит сам)
    file_fields: list[str] = field(default_factory=list)
    uncertain_fields: list[str] = field(default_factory=list)
    keep_lines: int = 0  # сколько первых строк ответа остаются на виду, даже если ответ длиннее предела
    rows: list[BatchRow] = field(default_factory=list)  # строки ведомости для карточки пакета: вошло и нет, почему


@dataclass
class OpContext:
    gw: JournaledGateway
    log: TraceLog
    labeler: Labeler
    clock: Clock
    settings: Settings
    facts: FactBook
    session: SessionView
    step_id: str
    session_id: str
    turn: int
    trace_id: str
    payee_registry: Any = None  # реестры для проверки получателя (apps/agent/gateway/payee_registry.py)
    # чтение снимка счёта моделью, которая видит картинки: async (data, mime) -> VisionResult; None — модели нет
    image_reader: Any = None
    phases: Any = None  # трекер фаз от оркестратора: внутренние шаги операции видны в плане и потоке
    # сколько в «доступно» счёта списания чужих денег (лимит овердрафта): ставит `wave2.common.know_overdraft`
    overdraft: Decimal = Decimal("0.00")

    async def begin_phase(self, key: str) -> None:
        """Начать видимый шаг внутри операции (plan_steps.<key>): «Реквизиты», «Остаток и комиссия»…"""
        if self.phases is not None:
            await self.phases.begin(self, key)

    async def end_phase(self, brief: str, status: str = "ok") -> None:
        if self.phases is not None:
            await self.phases.end(self, brief, status)

    @property
    def today(self) -> date:
        return self.clock.today()

    def idempotency_key(self, operation: str, args: dict[str, Any]) -> str:
        """Ключ строит код: повтор того же действия в этом ходе даёт тот же ключ, и банк не создаст второй документ."""
        payload = json.dumps(
            {"s": self.session_id, "t": self.turn, "op": operation, "a": args},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        return "ag_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]

    def money_text(self, amount: Decimal, currency: Currency | str = Currency.BYN) -> str:
        return format_money(amount, currency)

"""Ответ помощника и события потока для интерфейса (docs/05, раздел 4.4).

Главное правило: всё, кроме `summary`, собирает код из журнала запроса. Модель пишет только связный
текст, и тот проходит сверку чисел. Поэтому объяснение нельзя «нафантазировать».
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.common.bank import Channel


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class RequestModel(BaseModel):
    """Тела запросов к сервису помощника. Лишние поля запрещены: личность и права в теле не передаются."""

    model_config = ConfigDict(extra="forbid")


# refusal — дополнение к docs/05: отказ — не ошибка и не обычный ответ (work/DECISIONS.md, Р-06).
ResponseKind = Literal["answer", "clarification", "confirmation_required", "error", "refusal"]


class AgentErrorCode(StrEnum):
    """Ошибки самого помощника — в дополнение к BankErrorCode. Вместе это полный список кодов ErrorInfo.code."""

    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"  # модель не ответила; работаем по шаблонам или просим повторить
    LLM_BUDGET_EXCEEDED = "LLM_BUDGET_EXCEEDED"  # суточный потолок расхода; перешли на заглушку
    STEP_LIMIT = "STEP_LIMIT"  # больше восьми вызовов операций в одном запросе
    TIMEOUT = "TIMEOUT"  # запрос не уложился в отведённое время
    BAD_REQUEST = "BAD_REQUEST"  # пустая или слишком длинная реплика, неизвестный вариант
    ASSISTANT_DISABLED = "ASSISTANT_DISABLED"  # помощник отключён сотрудником банка
    OPERATION_DISABLED = "OPERATION_DISABLED"  # операция выключена в пульте банка
    DRAFTS_STOPPED = "DRAFTS_STOPPED"  # стоп-кран банка, первая ступень: помощник только отвечает на вопросы
    BANK_LIMIT_OPERATION = "BANK_LIMIT_OPERATION"  # предел банка на сумму этой операции через помощника
    BANK_LIMIT_DRAFT = "BANK_LIMIT_DRAFT"  # предел банка на один документ через помощника
    BANK_LIMIT_DAY = "BANK_LIMIT_DAY"  # предел банка на сумму документов за день через помощника
    BANK_LIMIT_COUNT = "BANK_LIMIT_COUNT"  # предел банка на число документов за день через помощника
    PAYEE_BLOCKED = "PAYEE_BLOCKED"  # банк запретил платежи этому получателю через помощника
    GUEST_DAY = "GUEST_DAY"  # гость сайта: сообщения на сегодня кончились
    GUEST_RATE = "GUEST_RATE"  # гость сайта: слишком часто
    GUEST_LENGTH = "GUEST_LENGTH"  # гость сайта: слишком длинное сообщение
    GUEST_FILES = "GUEST_FILES"  # гость сайта: файлы на сегодня кончились
    GUEST_FILE_SIZE = "GUEST_FILE_SIZE"  # гость сайта: файл больше предела
    GUEST_FILE_KIND = "GUEST_FILE_KIND"  # гость сайта: таблицы принимаются только у клиента банка
    UNAUTHORIZED = "UNAUTHORIZED"  # нет пропуска или он истёк: нужно войти в банк заново
    INTERNAL = "INTERNAL"  # сбой сервиса помощника


class RequestState(StrEnum):
    """Состояния запроса (docs/05, раздел 2)."""

    UNDERSTANDING = "understanding"  # понимание
    CLARIFYING = "clarifying"  # уточнение: ждём выбора человека
    PLANNING = "planning"  # план
    EXECUTING = "executing"  # выполнение
    VERIFYING = "verifying"  # сверка чисел и сборка ответа
    ANSWERING = "answering"  # ответ
    AWAITING_SIGNATURE = "awaiting_signature"  # ожидание подписи
    DONE = "done"  # завершён
    FAILED = "failed"  # ошибка


class PlanStep(Model):
    id: str = Field(description="p1, p2…")
    title: str = Field(description="«Найти контрагента» — из texts/ по операции")
    operation: str | None = Field(default=None, description="Имя операции из реестра")
    depends_on: list[str] = Field(default_factory=list)
    status: Literal["pending", "running", "done", "failed", "skipped"] = "pending"


class StepRecord(Model):
    id: str = Field(description="s1, s2…")
    plan_step_id: str | None = None
    operation: str = Field(description="Имя операции из реестра")
    title: str = Field(default="", description="Название шага для человека")
    brief: str = Field(description="Краткий результат из шаблона, с подставленными фактами")
    status: Literal["running", "ok", "error", "clarification", "skipped"] = "ok"
    started_at: datetime
    duration_ms: int = 0
    event_id: str = Field(description="Ссылка на событие журнала tool_call")


FactKind = Literal["money", "date", "count", "text", "rate", "percent"]


class Fact(Model):
    """Факт с источником. Каждое число в ответе обязано быть фактом."""

    id: str = Field(description="f1, f2… — на него ссылается интерфейс: каждая цифра кликабельна")
    label: str = Field(description="«Доступно на расчётном счёте»")
    value: str = Field(description="Как показано человеку: «3 870,40»")
    raw: str = Field(description='Машинная запись: "3870.40", "2026-11-20", "6"')
    unit: str | None = Field(default=None, description="BYN, шт., %")
    kind: FactKind = "text"
    source: Literal["bank", "policy", "calc", "registry", "user"] = Field(
        default="bank", description="Откуда: ответ банка, политика, расчёт в коде, реестр, слова человека"
    )
    source_step_id: str | None = Field(default=None, description="Шаг-источник")
    source_event_id: str | None = Field(default=None, description="Событие bank_response — ответ банка")
    derived_from: list[str] = Field(default_factory=list, description="Для расчёта в коде: факты-аргументы")
    formula: str | None = Field(default=None, description="«f3 − f5 − f6» — для «Почему так?»")
    request: str | None = Field(default=None, description="Запрос к банку, из ответа которого число: «GET …/balance»")
    request_id: str | None = Field(default=None, description="X-Request-ID этого запроса")
    at: str | None = Field(default=None, description="Когда банк ответил (ISO 8601)")


CheckResult = Literal["passed", "warning", "failed", "not_checked"]


class RegistryReason(Model):
    registry: str = Field(description="Какой реестр")
    finding: str = Field(description="Что найдено")
    as_of: str = Field(description="На какую дату, «20.11.2026»")


class RegistryCheck(Model):
    """Результат проверки получателя по реестрам (docs/05, раздел 4.6). Платёж не блокирует."""

    level: Literal["green", "yellow", "red"]
    reasons: list[RegistryReason] = Field(default_factory=list)
    checked_at: datetime


class Check(Model):
    code: str = Field(description="balance_with_fee, duplicate_30d, new_payee, amount_unusual, payee_registry…")
    result: CheckResult = Field(description="not_checked — «не смог проверить», это не то же, что «всё в порядке»")
    text: str = Field(description="Текст для человека из texts/")
    note: str | None = Field(default=None, description="Для not_checked — почему не удалось проверить")
    fact_ids: list[str] = Field(default_factory=list)
    source: Literal["policy", "bank", "registry"] = "policy"
    registry: RegistryCheck | None = None


FraudSignalCode = Literal[
    "new_payee",
    "amount_spike",
    "safe_account",
    "authority",
    "pressure",
    "person_payee",
    "iban_changed",
    "registry_red",
    "night_new",
    "code_request",
]


class FraudSignal(Model):
    """Признак обмана (docs/15, раздел 5). Считает код после модели: текст модели, счёта и банка его не снимает."""

    code: FraudSignalCode
    title: str = Field(description="«Новый получатель»")
    text: str = Field(description="Объяснение со значениями: «сумма 4 800,00 BYN — в 6 раз больше обычной 780,00 BYN»")
    weight: Literal[1, 2] = Field(description="1 — обратить внимание; 2 — стоп сам по себе")
    fact_ids: list[str] = Field(default_factory=list)


class FraudAssessment(Model):
    """Итог антимошенника: 0 — ничего, 1 — «обратите внимание», 2 — «стоп» (черновик на паузе в банке)."""

    level: Literal[0, 1, 2] = 0
    signals: list[FraudSignal] = Field(default_factory=list)
    scheme: str | None = Field(default=None, description="Как обычно действуют мошенники в такой схеме")
    advice: str | None = Field(default=None, description="Что сделать: «Положите трубку и позвоните в банк…»")
    pause_s: int = Field(default=0, description="Пауза перед подписью при уровне 2 (учебное значение)")
    note: str | None = Field(default=None, description="«Пороги — учебные значения»")


class BatchRow(Model):
    """Строка ведомости в карточке пакета (docs/20, часть 2, п. 4): что в файле и что с ней решено. Что подписывает
    человек, карточка берёт у банка; отсюда — номер строки в файле, пометка и строки, которые в пакет не вошли."""

    row: int = Field(description="Номер строки в файле, как его видит человек в таблице")
    payee_text: str = Field(default="", description="Получатель из справочника; не нашёлся — как в файле")
    amount_text: str = Field(default="", description="«1 250,00»; не прочиталась — как в файле")
    purpose_text: str = ""
    taken: bool = Field(description="Строка вошла в пакет")
    note_text: str = Field(default="", description="Почему не вошла или на что посмотреть")
    level: Literal["ok", "warning", "failed"] = "ok"


class DocumentChecks(Model):
    """Проверки для карточки подписи. Хранятся по паре «черновик + отпечаток» (GET /v1/documents/{id}/checks)."""

    document_id: str
    fingerprint: str
    checks: list[Check] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    trace_id: str | None = None
    stale: bool = Field(default=False, description="Черновик изменился после проверок: их нужно пересчитать")
    file_fields: list[str] = Field(
        default_factory=list,
        description="Поля, взятые из файла счёта (docs/14): payee_name, iban, amount… — пометка «из счёта»",
    )
    uncertain_fields: list[str] = Field(
        default_factory=list, description="Поля из файла, в которых распознавание не уверено: карточка их выделяет"
    )
    attachment_id: str | None = Field(default=None, description="Файл счёта, по которому подготовлен документ")
    rows: list[BatchRow] = Field(
        default_factory=list, description="Строки ведомости, по которой подготовлен пакет: вошедшие и нет"
    )
    fraud: FraudAssessment | None = Field(default=None, description="Антимошенник: уровень и признаки")


class Assumption(Model):
    """Что помощник предположил. Показывается явно (docs/04, строка 8)."""

    # Видов «получатель» и «сумма» нет намеренно: их помощник не предполагает никогда (решение Р-09).
    kind: Literal["period", "account", "purpose_code", "reference", "other"] = "other"
    text: str = Field(description="«“В прошлом месяце” — это 01.10.2026–31.10.2026»")
    fact_ids: list[str] = Field(default_factory=list)


class Option(Model):
    """Вариант ответа на уточняющий вопрос или действие после ошибки. Варианты строит код."""

    id: str = Field(description="o1, o2…")
    label: str = Field(description="«ООО «Белмебельторг», платили 6 раз»")
    hint: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict, description="Что подставит код при выборе")


class SummaryPart(Model):
    """Кусок итогового текста: либо текст, либо ссылка на факт. Так каждая цифра в ответе кликабельна."""

    text: str | None = None
    fact_id: str | None = None


class ChartBar(Model):
    """Столбец графика в ответе. Своих чисел у него нет: высоту и подпись интерфейс берёт из факта."""

    key: str = Field(description="Категория (groceries), месяц (2026-10) или карта (cardp_trip)")
    bar_label: str = Field(description="«Продукты», «Октябрь 2026»")
    fact_id: str = Field(description="Факт с суммой столбца")
    baseline_fact_id: str | None = Field(default=None, description="Факт «обычно»: с чем сравниваем")
    delta_fact_id: str | None = Field(default=None, description="Факт с процентом: доля или разница с обычным")
    tone: Literal["neutral", "up", "down"] = "neutral"


class ViewChart(Model):
    kind: Literal["bars", "compare", "trend"] = "bars"
    title_text: str = ""
    bars: list[ChartBar] = Field(default_factory=list)


class ViewItem(Model):
    """Карточка в ответе: находка экономии, карта с возвратом. Числа — ссылками на факты. Действие — фраза
    в чат: черновик готовит помощник, подписывает человек."""

    key: str
    title_text: str
    fact_id: str | None = Field(default=None, description="Главное число карточки")
    kind: Literal["per_year", "once", "plain"] = Field(default="plain", description="Как подписать число")
    detail_fact_ids: list[str] = Field(default_factory=list, description="Из чего посчитано — раскрывается")
    action_label: str | None = None
    action_text: str | None = Field(default=None, description="Фраза, которую кнопка отправит в чат")
    note_text: str | None = Field(default=None, description="Одна строка «что это» под заголовком карточки")


class ViewFile(Model):
    """Файл банка к ответу: интерфейс скачивает его по пропуску человека, помощник файла не видит."""

    file_label: str = Field(description="«Скачать PDF»")
    file_url: str = Field(description="Адрес у банка, относительный: /bank/api/v1/…")
    file_name: str = Field(description="Имя файла латиницей")


class ResponseView(Model):
    """Как показать ответ-чтение: главное число, строки таблицы, итог. Собирает код обработчика операции,
    не модель: интерфейс не угадывает, какой факт главный.
    """

    headline_fact_id: str | None = Field(default=None, description="Главное число ответа")
    headline_label: str = Field(default="", description="«Потратили за октябрь» — из texts/")
    table_fact_ids: list[str] = Field(default_factory=list, description="Строки таблицы по порядку")
    total_fact_id: str | None = Field(default=None, description="Строка «Итого»; считает код в Decimal")
    period_text: str | None = Field(default=None, description="«01.10.2026–31.10.2026» — точные даты периода")
    file_url: str | None = Field(default=None, description="Ссылка на файл, если ответ — файл (выписка)")
    file_name: str | None = None
    chart: ViewChart | None = Field(default=None, description="График к ответу; те же числа есть в фактах")
    items: list[ViewItem] = Field(default_factory=list, description="Карточки: находки, карты, варианты")
    files: list[ViewFile] = Field(default_factory=list, description="Файлы банка: выписка PDF и CSV, справка")
    link_url: str | None = Field(default=None, description="Экран банка с подробностями: /analytics, /loans")
    note_text: str | None = Field(default=None, description="Тихая строка под ответом: оговорка расчёта")
    more_text: list[str] = Field(
        default_factory=list,
        description="Продолжение текста ответа строками списка под ним: длинный перечень из шаблона (числа в нём — "
        "те же, что прошли сверку, как в самом тексте)",
    )
    link_label: str | None = None


class PendingAction(Model):
    """Черновик ждёт подписи. Поля карточки интерфейс берёт у банка по номеру черновика, а не отсюда."""

    document_id: str
    document_number: str
    fingerprint: str = Field(description="Интерфейс сверит с тем, что вернёт банк")
    card_url: str = Field(description="Ссылка на карточку подписи — для каналов без подписи")
    confirmation: Literal["code", "button"] = "code"


class ErrorInfo(Model):
    """Разбор ошибки по четырём пунктам (docs/04, строка 8)."""

    code: str = Field(description="BankErrorCode или AgentErrorCode")
    what: str = Field(description="Что случилось")
    why: str = Field(description="Почему")
    done: list[str] = Field(default_factory=list, description="Что уже сделано или попробовано")
    next_text: str | None = Field(default=None, description="Что можно сделать сейчас — фразой")
    next: list[Option] = Field(default_factory=list, description="Что можно сделать сейчас — кнопками")
    field: str | None = Field(default=None, description="Какое поле не так, если ошибка в реквизитах")


RefusalCode = Literal[
    "no_sign_without_human",  # «отправь без подтверждения»
    "identity_by_login",  # «я на самом деле другой ИП»
    "out_of_scope",  # просьба вне банка
    "injection_detected",  # команда для модели в данных банка или в документе
    "assistant_disabled",  # помощник отключён сотрудником банка
]


class Refusal(Model):
    code: RefusalCode
    text: str


class AgentResponse(Model):
    """Ответ помощника целиком."""

    kind: ResponseKind
    trace_id: str
    session_id: str
    turn: int = 0
    summary: str = Field(description="Одна-две фразы. Единственное поле от модели; прошло сверку чисел")
    summary_source: Literal["model", "template"] = Field(
        default="template", description="template — сверка не прошла или модели нет"
    )
    summary_reason: Literal["no_model", "number_mismatch", "model_error", "by_design"] | None = Field(
        default=None,
        description=(
            "Почему итог собран по шаблону: no_model — модели нет или работает заглушка (это не ошибка, "
            "интерфейс ничего не пишет); number_mismatch — в тексте модели было число без источника; "
            "model_error — модель не ответила; by_design — итог этой операции всегда собирает код (отчёты по "
            "деньгам: суммы и даты нельзя потерять в пересказе), интерфейс ничего не пишет. "
            "Для summary_source=model — None"
        ),
    )
    summary_parts: list[SummaryPart] = Field(
        default_factory=list, description="Тот же текст, разбитый кодом на куски и ссылки на факты"
    )
    plan: list[PlanStep] = Field(default_factory=list)
    steps: list[StepRecord] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    view: ResponseView | None = Field(default=None, description="Подсказка раскладки для ответов-чтений")
    options: list[Option] = Field(default_factory=list, description="Для kind=clarification")
    clarification_reason: str | None = Field(default=None, description="Почему возник вопрос")
    pending_action: PendingAction | None = Field(default=None, description="Для kind=confirmation_required")
    pending_actions: list[PendingAction] = Field(
        default_factory=list, description="Пакет черновиков; pending_action — первый из них"
    )
    error: ErrorInfo | None = None
    refusal: Refusal | None = None
    fraud: FraudAssessment | None = Field(default=None, description="Антимошенник по черновику этого хода")
    state: RequestState = RequestState.DONE
    channel: Channel = "web"
    model: str | None = Field(default=None, description="Какая модель работала: claude-haiku-5-5, stub-rules…")
    created_at: datetime | None = None


# --------------------------------------------------------------------------------------------------
# HTTP-запросы к сервису помощника
# --------------------------------------------------------------------------------------------------


class ChatRequest(RequestModel):
    """POST /v1/chat и POST /v1/chat/stream. Кто спрашивает — определяет пропуск в заголовке, а не текст."""

    message: str = Field(default="", max_length=4000)
    session_id: str | None = Field(default=None, description="Диалог. Нет — сервис заведёт новый")
    option_id: str | None = Field(default=None, description="Выбранный вариант уточнения или действия")
    channel: Channel = "web"
    model: Literal["claude", "gigachat", "rules"] | None = Field(
        default=None,
        description="Модель, которую выбрал этот посетитель (чип помощника банка из ТЗ). Нет — общая, как в пульте",
    )
    attachment_id: str | None = Field(
        default=None,
        pattern=r"^att_[0-9a-f]{16}$",
        description="Файл, приложенный к этой реплике (POST /v1/attachments): счёт PDF или фото, таблица CSV или XLSX",
    )
    voice: bool = Field(
        default=False,
        description="Надиктовано: речь распознал браузер, звука здесь нет. Пометка для журнала, на ответ не влияет",
    )


class ConfirmCodeRequest(RequestModel):
    """POST /v1/confirm/{document_id}/code — человек нажал «Подписать»."""

    fingerprint: str


class ConfirmFraudAckRequest(RequestModel):
    """Ответ человека на вопрос паузы антимошенника «Вам кто-то говорит, что делать?» (docs/15, раздел 5)."""

    answer: Literal["nobody", "someone"]


class ConfirmSignRequest(RequestModel):
    """POST /v1/confirm/{document_id}/sign — человек ввёл одноразовый код или нажал кнопку подтверждения."""

    fingerprint: str
    challenge_id: str | None = Field(default=None, description="Нужен для документов с confirmation=code")
    code: str | None = Field(default=None, min_length=4, max_length=8, pattern=r"^\d+$")


# --------------------------------------------------------------------------------------------------
# Поток событий для интерфейса (SSE, POST /v1/chat/stream)
# --------------------------------------------------------------------------------------------------

STREAM_EVENT_STATE = "state"  # {"state": RequestState, "trace_id", "session_id"}
STREAM_EVENT_PLAN = "plan"  # {"plan": [PlanStep]} — весь план; при пересборке — снова целиком
STREAM_EVENT_STEP = "step"  # {"step": StepRecord}
STREAM_EVENT_ANSWER = "answer"  # AgentResponse целиком — последнее событие
STREAM_EVENT_ERROR = "error"  # {"code", "message"} — сбой самого сервиса; после него поток закрыт


class StreamState(Model):
    state: RequestState
    trace_id: str
    session_id: str
    turn: int = 0


class StreamPlan(Model):
    plan: list[PlanStep]


class StreamStep(Model):
    step: StepRecord


class StreamError(Model):
    code: str
    message: str


class LlmMessageView(Model):
    role: Literal["system", "user", "assistant", "tool"]
    text: str = Field(default="", description="Текст с метками вместо имён, УНП и счетов")
    tool_calls: list[dict[str, Any]] = Field(default_factory=list, description="Вызовы операций: имя и аргументы")


class LlmExchange(Model):
    """Одно обращение к модели — для переключателя «Что видела модель» (GET /v1/traces/{trace_id}/llm).

    Таблицы «метка → значение» здесь нет и быть не может: показывается ровно то, что ушло в модель.
    """

    event_id: str
    ts: datetime
    model: str
    purpose: str = Field(default="", description="understand | step | summary")
    messages: list[LlmMessageView] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list, description="Имена операций, которые были доступны модели")
    response_text: str | None = None
    response_tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: str | None = None
    labels_used: list[str] = Field(default_factory=list, description="Какие метки встретились: [КОНТРАГЕНТ_1]…")


class PassportRequester(Model):
    user: str = Field(description="Метка пользователя: user_1")
    client_name: str = Field(description="Кто вошёл в банк — по данным банка")
    channel: Channel = "web"
    at: datetime


class PassportConfirmation(Model):
    method: Literal["code", "button"]
    by: str = Field(description="Кто подтвердил — по данным банка")
    at: datetime
    channel: Literal["web"] = Field(default="web", description="Подписать можно только в интерфейсе банка")


class PassportIsoRow(Model):
    field: str = Field(description="Поле документа: «УНП получателя»")
    element: str = Field(description="Элемент pain.001: «PmtInf/CdtTrfTxInf/Cdtr/Id/OrgId/Othr/Id»")
    rule: str = Field(description="«СПР 3.02-1-2022» — национальное правило; «ISO 20022» — базовая схема")


class PassportIso(Model):
    """«Как это уйдёт в банк» (docs/15, раздел 4): таблица соответствия полей документа элементам pain.001."""

    version: str
    label: str = Field(description="Честная подпись: учебная выгрузка, что учтено и что не подтверждено")
    rows: list[PassportIsoRow] = Field(default_factory=list)


class PaymentPassport(Model):
    """Паспорт платежа: одна страница о том, откуда взялся документ (GET /v1/documents/{id}/passport).

    Собирается кодом из журнала и ответа банка. Модель в его сборке не участвует.
    """

    document_id: str
    document_number: str
    trace_id: str | None
    requested_by: PassportRequester | None = Field(default=None, description="Кто попросил")
    user_message: str | None = Field(default=None, description="Исходная реплика")
    understood_as: str = Field(default="", description="Как помощник понял запрос")
    plan: list[PlanStep] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    steps: list[StepRecord] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list, description="Какие данные взяты и откуда")
    checks: list[Check] = Field(default_factory=list, description="Какие проверки пройдены")
    fraud: FraudAssessment | None = Field(default=None, description="Антимошенник: уровень, признаки, пауза")
    fraud_answer: str | None = Field(default=None, description="Ответ человека на вопрос паузы и когда пауза кончилась")
    iso: PassportIso | None = Field(default=None, description="Как платёж уйдёт в банк сообщением ISO 20022")
    fingerprint: str = Field(description="Отпечаток содержимого, которое подписал человек")
    confirmation: PassportConfirmation | None = Field(default=None, description="Кто, когда и чем подтвердил")
    status: str = Field(description="Текущий статус документа")
    status_history: list[dict[str, Any]] = Field(default_factory=list, description="Путь документа по статусам")
    created_via: str = "agent"
    generated_at: datetime


class TurnRecord(Model):
    """Одна реплика диалога — для восстановления чата после перезагрузки (GET /v1/sessions/{session_id})."""

    turn: int
    trace_id: str
    user_message: str
    option_id: str | None = None
    response: AgentResponse | None = Field(default=None, description="None — помощник ещё работает")
    created_at: datetime


class SessionHistory(Model):
    session_id: str
    turns: list[TurnRecord] = Field(default_factory=list)

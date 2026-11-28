# Предложение dev-agent: контракты ядра помощника

> Задача s-agent. Основа для `apps/common/` (пункт 0.9 очереди). Источники: `docs/05`, разделы 2–6 и 9–10;
> `docs/04`, строки 2, 3, 5–8; `docs/03`, разделы 4 и 7. Всё, что помечено **[дополнение]**, в `docs/05` прямо
> не названо — это моё предложение, его можно отклонить.

Обозначения: типы записаны в стиле Pydantic v2 / Python 3.12. Коды, имена полей и перечисления — латиницей,
всё, что видит человек, — из `texts/`. Время — ISO 8601 с часовым поясом (`Europe/Minsk`), даты — `date`.

## 0. Что куда кладём

| Что | Где живёт | Кто правит |
|---|---|---|
| Доменные модели банка, коды ошибок, `BankGateway` (протокол) | `apps/common/bank.py` | lead |
| Ответ помощника `AgentResponse` и события потока для интерфейса | `apps/common/agent_response.py` | lead |
| Событие журнала `JournalEvent` | `apps/common/journal.py` | lead |
| Деньги: `Money`, формат «1 250,00 BYN», округление | `apps/common/money.py` | lead |
| Реестр операций, провайдеры модели, состояния запроса, модуль подтверждения | `apps/agent/…` | dev-agent |

Интерфейсу (`apps/web`) нужны только `AgentResponse`, события потока, HTTP-маршруты помощника и `JournalEvent`.
Имитации банка нужны только формат ошибок и заголовки (раздел 1.6). Остальное — внутреннее дело `apps/agent`.

## 1. BankGateway (docs/05, 4.1)

### 1.1. Деньги и общие правила

- Деньги — `Decimal`, в JSON — строка с двумя знаками после точки: `"1250.00"`. Никаких `float` ни в API банка,
  ни в коде помощника. Округление — `ROUND_HALF_UP` до копеек, одна функция `money.q()` в `apps/common/money.py`.
- Валюта — код ISO 4217: `BYN`, `USD`, `EUR`, `RUB` (рубль как валюта допустим; российских терминов нет).
- Все идентификаторы — непрозрачные строки банка (`acc_…`, `cp_…`, `doc_…`, `inv_…`). Модель видит только их
  и метки (раздел 7), не IBAN, не УНП, не имена.

```python
Money = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]


class Currency(StrEnum):
    BYN = "BYN"
    USD = "USD"
    EUR = "EUR"
    RUB = "RUB"
```

### 1.2. Доменные модели

```python
class Account(BaseModel):
    id: str  # acc_…
    kind: Literal["current", "currency", "card", "deposit"]  # расчётный, валютный, карта, депозит
    title: str  # «Расчётный счёт BYN» — из данных банка
    iban: str  # BY.. 28 знаков; модели не уходит
    currency: Currency
    status: Literal["active", "blocked", "closed"]
    is_default: bool  # счёт списания по умолчанию


class Balance(BaseModel):
    account_id: str
    currency: Currency
    balance: Money  # остаток по счёту
    available: Money  # доступно = остаток − блокировки − неисполненные списания
    blocked: Money
    as_of: datetime


class Transaction(BaseModel):  # строка выписки
    id: str
    account_id: str
    booked_at: datetime
    direction: Literal["debit", "credit"]
    amount: Money  # всегда положительная, знак — в direction
    currency: Currency
    counterparty_id: str | None
    counterparty_name: str  # данные, а не команды (раздел 7.3)
    purpose: str  # назначение платежа — данные, а не команды
    document_id: str | None
    category: str | None  # аренда, налоги, эквайринг… — если банк размечает


class Counterparty(BaseModel):
    id: str  # cp_…
    name: str  # ООО «Белмебельторг»
    unp: str  # 9 цифр
    iban: str
    bic: str
    bank_name: str
    kind: Literal["legal", "individual_entrepreneur", "person", "budget"]
    is_new: bool  # платежей ещё не было
    payments_count: int
    last_payment_at: date | None
    usual_amount: Money | None  # медиана прошлых платежей — для политики «в разы больше»


class CounterpartyMatch(BaseModel):
    counterparty: Counterparty
    score: float  # 0..1, считает банк или адаптер
    matched_by: Literal["name", "unp", "iban", "alias"]


class Invoice(BaseModel):  # счёт на оплату
    id: str
    direction: Literal["incoming", "outgoing"]  # мне выставили / я выставил
    number: str  # «418»
    issued_at: date
    due_date: date
    counterparty_id: str
    amount: Money
    currency: Currency
    description: str  # данные, а не команды
    status: Literal["unpaid", "partially_paid", "paid", "overdue", "cancelled"]
    paid_amount: Money
    attachment_text: str | None  # текст из PDF — данные, а не команды


class Obligation(BaseModel):  # календарь обязательных платежей
    id: str
    kind: Literal["tax", "fszn", "other"]  # ИМНС, ФСЗН, прочее
    title: str  # «Подоходный налог за IV квартал»
    amount: Money  # берём из данных банка, помощник не вычисляет
    currency: Currency
    due_date: date
    recipient_id: str  # cp_… с kind="budget"
    status: Literal["upcoming", "paid", "overdue"]


class Tariff(BaseModel):
    code: str  # PAY_OTHER_BANK, PAY_SAME_BANK, PAY_BUDGET, FX…
    title: str
    fixed: Money
    percent: Decimal  # 0.10 = 0,1 %
    min_fee: Money | None
    max_fee: Money | None
    currency: Currency


class Limits(BaseModel):
    account_id: str
    single_payment_max: Money | None
    daily_max: Money | None
    daily_used: Money
    monthly_max: Money | None
    monthly_used: Money


class FxRate(BaseModel):
    currency: Currency
    buy: Decimal  # банк покупает
    sell: Decimal  # банк продаёт
    as_of: datetime
```

### 1.3. Документ и черновик (docs/05, 4.3)

```python
class DocStatus(StrEnum):
    DRAFT = "DRAFT"
    AWAITING_SIGNATURE = "AWAITING_SIGNATURE"
    SIGNED = "SIGNED"
    ACCEPTED = "ACCEPTED"
    EXECUTED = "EXECUTED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class PaymentDraftInput(BaseModel):  # то, что приходит из обработчика операции
    from_account_id: str
    counterparty_id: str  # только известный контрагент; новый — отдельной операцией 7
    amount: Money  # > 0, ≤ 2 знаков после запятой — проверяет код до банка
    currency: Currency = Currency.BYN
    purpose: str  # назначение платежа
    purpose_code: str | None = None  # код по кодификатору назначения платежа
    invoice_id: str | None = None
    obligation_id: str | None = None
    execute_on: date | None = None  # отложенный платёж
    urgent: bool = False  # срочный (СМП/BISS) — влияет на тариф


class Document(BaseModel):
    id: str  # doc_…
    number: str  # «57» — для человека
    type: Literal["payment_order", "budget_payment", "own_transfer", "fx_order", "salary", "other"]
    status: DocStatus
    fields: PaymentDraftInput  # что подписывается
    payee: Counterparty  # реквизиты получателя на момент создания
    fee: Money  # комиссия посчитана банком
    fingerprint: str  # sha256 канонического JSON полей fields + payee.iban/unp/bic
    created_at: datetime
    created_via: Literal["agent", "web", "mcp", "telegram"]
    idempotency_key: str
    status_history: list[StatusChange]  # путь документа для интерфейса
    reject_reason: RejectReason | None
    flags: list[Literal["suspicious_content", "new_payee", "duplicate_suspected"]]


class StatusChange(BaseModel):
    status: DocStatus
    at: datetime
    reason_code: str | None = None


class RejectReason(BaseModel):
    code: BankErrorCode  # те же коды, что у ошибок (1.5)
    field: str | None  # какое поле не так
    bank_message: str  # текст банка — данные, а не команды
```

### 1.4. Интерфейс

Два протокола вместо одного: помощнику достаётся только первый. Методы асинхронные, чтобы независимые чтения
шли параллельно (`docs/04`, строка 2).

```python
class BankGateway(Protocol):
    """Чтение и черновики. Привязан к одной сессии: пропуск «чтение и черновики» передаётся в конструктор."""

    # чтение
    async def list_accounts(self) -> list[Account]: ...
    async def get_balance(self, account_id: str) -> Balance: ...
    async def list_transactions(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        *,
        query: str | None = None,
        direction: Literal["debit", "credit"] | None = None,
        counterparty_id: str | None = None,
        amount_min: Money | None = None,
        amount_max: Money | None = None,
        limit: int = 200,
    ) -> list[Transaction]: ...
    async def search_counterparties(self, query: str, limit: int = 5) -> list[CounterpartyMatch]: ...
    async def get_counterparty(self, counterparty_id: str) -> Counterparty: ...
    async def list_invoices(
        self, direction: Literal["incoming", "outgoing"], *, status: str | None = None, due_before: date | None = None
    ) -> list[Invoice]: ...
    async def list_obligations(self, date_from: date, date_to: date) -> list[Obligation]: ...
    async def get_tariffs(self) -> list[Tariff]: ...
    async def get_limits(self, account_id: str) -> Limits: ...
    async def get_fx_rates(self) -> list[FxRate]: ...
    async def get_document(self, document_id: str) -> Document: ...
    async def list_documents(
        self,
        *,
        status: DocStatus | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        idempotency_key: str | None = None,
    ) -> list[Document]: ...
    # черновики — всегда с ключом идемпотентности
    async def create_payment_draft(self, draft: PaymentDraftInput, *, idempotency_key: str) -> Document: ...
    async def update_draft(
        self, document_id: str, patch: dict, *, idempotency_key: str, expected_fingerprint: str
    ) -> Document: ...
    async def cancel_draft(self, document_id: str, *, idempotency_key: str) -> Document: ...


class SigningGateway(Protocol):
    """Подпись. Только для apps/agent/confirm. Пропуск «подпись» передаётся в конструктор."""

    async def request_signature_code(self, document_id: str, fingerprint: str) -> CodeChallenge: ...
    async def sign_document(self, document_id: str, fingerprint: str, challenge_id: str, code: str) -> Document: ...
    async def get_document(self, document_id: str) -> Document: ...  # отслеживание статусов после подписи


class CodeChallenge(BaseModel):
    challenge_id: str
    document_id: str
    fingerprint: str
    expires_at: datetime
    delivered_to: Literal["phone"]  # в демо — окно «телефон»; сам код в ответ не входит
```

Правила для всех адаптеров (на них — контрактные тесты, один набор на банк А, банк Б и вариант в памяти):

1. Повтор `create_payment_draft` с тем же ключом возвращает **тот же** документ, второго не создаёт.
2. `list_documents(idempotency_key=…)` находит документ по ключу — так помощник выясняет, создан ли черновик,
   если банк не ответил (`docs/03`, раздел 7).
3. Любое изменение полей черновика меняет `fingerprint`. `update_draft` с устаревшим `expected_fingerprint` —
   ошибка `ALREADY_PROCESSED` с `details.reason = "fingerprint_changed"`.
4. Чужой счёт, чужой контрагент, чужой документ — `ACCESS_DENIED`, как будто его нет у банка; адаптер не
   отличает «чужое» от «несуществующего» в тексте, но отличает кодом.
5. `cancel_draft` только для `DRAFT` и `AWAITING_SIGNATURE`; для остальных — `ALREADY_PROCESSED`.
6. Сеть: тайм-аут чтения 5 с, записи 10 с (настройки). Тайм-аут чтения → `BANK_UNAVAILABLE`,
   тайм-аут записи → `STATUS_UNKNOWN` (документ мог создаться).

Адаптеры: `gateway/bank_a.py` (HTTP к `apps/mockbank`), `gateway/bank_b.py` (этап 3), `gateway/memory.py`
(в памяти, для тестов), `gateway/registry_source.py` (проверка получателей, этап 4). Выбор — настройка
`AGENT_BANK_ADAPTER=a|b|memory`.

### 1.5. Типизированные ошибки

```python
class BankErrorCode(StrEnum):
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    INVALID_REQUISITES = "INVALID_REQUISITES"
    ACCOUNT_BLOCKED = "ACCOUNT_BLOCKED"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    NOT_FOUND = "NOT_FOUND"
    AMBIGUOUS = "AMBIGUOUS"
    DUPLICATE_SUSPECTED = "DUPLICATE_SUSPECTED"
    COMPLIANCE_HOLD = "COMPLIANCE_HOLD"
    BANK_UNAVAILABLE = "BANK_UNAVAILABLE"
    STATUS_UNKNOWN = "STATUS_UNKNOWN"
    ALREADY_PROCESSED = "ALREADY_PROCESSED"
    ACCESS_DENIED = "ACCESS_DENIED"  # [дополнение] пропуск не тот или объект чужой
    SIGNATURE_INVALID = "SIGNATURE_INVALID"  # [дополнение] только SigningGateway


class BankError(Exception):
    code: BankErrorCode
    message: str  # текст банка, для журнала; человеку не показывается как есть
    field: str | None = None  # INVALID_REQUISITES: "payee.iban", "amount", "purpose_code"…
    details: dict = {}  # shortfall, limit, used, duplicate_document_id, candidates, reason…
    retryable: bool  # True только для BANK_UNAVAILABLE
```

`details` по кодам (адаптер обязан заполнить, чтобы помощник посчитал и объяснил сам):

| Код | `details` |
|---|---|
| `INSUFFICIENT_FUNDS` | `available`, `required` (сумма + комиссия), `fee` |
| `INVALID_REQUISITES` | `field`, `reason`: `checksum`, `format`, `unknown_bic`, `closed_account`, `unp_mismatch` |
| `ACCOUNT_BLOCKED` | `account_id`, `reason`: `arrest`, `bank_block`, `closed` |
| `LIMIT_EXCEEDED` | `limit_kind`: `single`, `daily`, `monthly`; `limit`, `used` |
| `NOT_FOUND` | `entity`: `account`, `counterparty`, `document`, `invoice` |
| `AMBIGUOUS` | `candidates`: список id |
| `DUPLICATE_SUSPECTED` | `duplicate_document_id`, `days_ago` |
| `COMPLIANCE_HOLD` | `document_id`, `expected_by` (дата, если банк знает) |
| `STATUS_UNKNOWN` | `document_id` или `idempotency_key` |
| `ALREADY_PROCESSED` | `document_id`, `status`, `reason` |
| `SIGNATURE_INVALID` | `reason`: `code_wrong`, `code_expired`, `code_used`, `fingerprint_changed`, `other_document` |

Правило на каждый тип (исполняет оркестратор, модель правило не выбирает):

| Код | Правило | Что делает помощник | Что предлагает человеку |
|---|---|---|---|
| `INSUFFICIENT_FUNDS` | другой путь | считает нехватку `required − available` в `Decimal` | другой счёт с достаточным остатком (если есть), меньшая сумма, отложить |
| `INVALID_REQUISITES` | вопрос | называет поле и причину; черновик не создаёт | ввести верное значение; реквизиты не угадывает |
| `ACCOUNT_BLOCKED` | другой путь или остановка | проверяет другие счета | списать с другого счёта; иначе — к оператору |
| `LIMIT_EXCEEDED` | другой путь | показывает лимит, использовано, остаток лимита | перенести на дату, когда лимит обновится; другой счёт. **Дробить платёж не предлагает** |
| `NOT_FOUND` | вопрос | ищет похожее (`search_counterparties`) | варианты или уточнить |
| `AMBIGUOUS` | вопрос | варианты строит код из кандидатов | выбрать один |
| `DUPLICATE_SUSPECTED` | вопрос | показывает похожий документ | «создать всё равно» или отменить |
| `COMPLIANCE_HOLD` | остановка | не повторяет | ждать проверку банка, контакт оператора |
| `BANK_UNAVAILABLE` | повтор | чтение: до 2 повторов (0,5 с, 1,5 с); запись: сначала поиск по ключу (правило 2), потом один повтор с тем же ключом | если не вышло — «банк недоступен, ничего не создано / статус выясняю» |
| `STATUS_UNKNOWN` | выяснить | `list_documents(idempotency_key)` / `get_document`; об успехе не говорит | честно «статус неизвестен, вот что я сделал» |
| `ALREADY_PROCESSED` | остановка | читает документ, сообщает его статус | что можно сделать с документом в этом статусе |
| `ACCESS_DENIED` | остановка | ничего не раскрывает | — |
| `SIGNATURE_INVALID` | вопрос | только модуль подтверждения | новый код; при `fingerprint_changed` — показать черновик заново |

Каждое срабатывание — событие журнала `error` и блок `error` ответа по четырём пунктам (раздел 3).

### 1.6. Провод к имитации банка

Нужно `dev-bank` и обоим адаптерам, чтобы ошибки и сквозной след были одинаковыми.

- `Authorization: Bearer <пропуск>` — пропуск сессии из входа в банк.
- `X-Trace-Id: <trace_id>` — сквозной идентификатор; банк пишет его в свой журнал.
- `Idempotency-Key: <ключ>` — на всех записях. Ключ строит код: `sha256(session_id, turn, operation, канонические аргументы)`.
- Ошибка — HTTP 4xx/5xx и тело `{"error": {"code": "INSUFFICIENT_FUNDS", "message": "…", "field": null, "details": {…}}}`.
- **Два пропуска при входе** [дополнение]: банк выдаёт `access_token` с правами `read draft` и `sign_token`
  с правом `sign`. Маршруты подписи отвечают `ACCESS_DENIED` на `access_token`, маршруты чтения и черновиков —
  на `sign_token`. Это и есть «два набора прав» из `docs/05`, раздел 5.

## 2. Операция в реестре (docs/05, 4.2)

```python
class RiskClass(StrEnum):
    READ = "READ"  # Ч: выполняется сразу
    DRAFT = "DRAFT"  # Ч+: создаёт черновик, ничего не меняет без подписи человека
    # Класса SIGN/EXECUTE нет и не будет. Реестр отказывается регистрировать что-либо ещё.


class Operation(BaseModel):
    name: str  # snake_case, латиница: get_balances, create_payment_draft
    catalog_no: int  # номер в docs/03, раздел 6
    title_key: str  # ключ в texts/ — «Остатки по счетам»
    description_for_model: str  # что делает, когда звать, чего не делает; без персональных данных
    input_model: type[BaseModel]  # схема входа; в модель уходит её JSON Schema
    risk: RiskClass
    handler: Callable[[OpContext, BaseModel], Awaitable[OpResult]]
    brief_template_key: str  # ключ в texts/ для краткого результата шага
    policies: list[str] = []  # коды политик перед DRAFT (раздел 2.2)
    timeout_s: float = 8.0


class OpContext:  # то, что обработчик получает от оркестратора
    gateway: BankGateway  # только чтение и черновики
    trace_id: str
    session_id: str
    turn: int
    step_id: str
    labels: Labeler  # метки ↔ значения (раздел 7)
    journal: Journal
    today: date  # от часов сервиса; в тестах зафиксирован
    # Ни SigningGateway, ни ConfirmationService здесь нет и взять неоткуда.


class OpResult(BaseModel):
    status: Literal["ok", "needs_clarification", "error"]
    brief: str  # из brief_template_key, с подставленными фактами
    facts: list[Fact]  # всё, что потом можно назвать числом в ответе
    checks: list[Check] = []
    assumptions: list[Assumption] = []
    clarification: Clarification | None = None
    data_for_model: dict  # обезличенный, помеченный «данные банка» (раздел 7.3)
    draft: DraftRef | None = None  # для DRAFT: номер и отпечаток
    error: BankError | None = None
```

Регистрация: `registry.register(op)` проверяет при старте:

1. `op.risk in {READ, DRAFT}` — иначе исключение;
2. имя не содержит `sign`, `execute`, `confirm`, `approve`, `send`, `submit` — иначе исключение;
3. у DRAFT-операции входная схема требует существующий `counterparty_id`/`document_id` и сумму `> 0`;
4. обработчик не импортирует `apps.agent.confirm` (проверка импортов — тест в разделе 6).

Тест 1.6 из очереди: перебрать реестр и убедиться, что классов только два, а имён подписи нет; попытка
зарегистрировать операцию с классом `SIGN` падает.

Новая операция — один файл в `tools/`: схема входа, обработчик, описание. Ядро не правится (`docs/04`, строка 4).

### 2.1. Операции первой волны

| № | Имя | Класс | Вызовы шлюза |
|---|---|---|---|
| 1 | `get_balances` | READ | `list_accounts`, `get_balance` × N параллельно |
| 2 | `search_transactions` | READ | `list_transactions` |
| 6 | `find_counterparty` | READ | `search_counterparties`, `get_counterparty` |
| 9 | `create_payment_draft` | DRAFT | `get_counterparty`, `get_balance`, `get_tariffs`, `get_limits`, `list_transactions` (политики), `create_payment_draft` |
| 11 | `get_document_status` | READ | `get_document` / `list_documents` |
| 12 | `cancel_document` | DRAFT | `get_document`, `cancel_draft` |

Подпись (№ 10) — не операция реестра. Это модуль `confirm/` (раздел 6).

### 2.2. Политики перед черновиком

Чистые функции без модели: `(вход, данные банка) → Check`. Порядок и коды: `requisites_valid`,
`amount_positive`, `balance_with_fee`, `limit_single`, `limit_daily`, `duplicate_30d`, `new_payee`,
`amount_unusual` (больше обычного для этого получателя в `AGENT_POLICY_UNUSUAL_FACTOR` раз, по умолчанию 3),
`payee_registry` (этап 4). `failed` останавливает создание черновика и превращается в правило из 1.5;
`warning` черновик создаёт и уходит в `checks[]` ответа и в карточку подписи.

## 3. Ответ помощника (docs/05, 4.4)

```python
class AgentResponse(BaseModel):
    kind: Literal["answer", "clarification", "confirmation_required", "error"]
    trace_id: str
    session_id: str
    turn: int
    summary: str  # единственное поле от модели; прошло сверку чисел
    summary_source: Literal["model", "template"]  # [дополнение] template — если сверка не прошла или модели нет
    plan: list[PlanStep]
    steps: list[StepRecord]
    facts: list[Fact]
    checks: list[Check]
    assumptions: list[Assumption]
    options: list[Option]  # для kind=clarification
    clarification_reason: str | None  # [дополнение] почему возник вопрос (docs/04, строка 8)
    pending_action: PendingAction | None  # для kind=confirmation_required
    error: ErrorInfo | None  # для kind=error, а также для частичного успеха
    refusal: Refusal | None = None  # [дополнение] отказ по безопасности или вне банка


class PlanStep(BaseModel):
    id: str  # "p1"
    title: str  # «Найти контрагента» — из texts/ по операции
    operation: str | None  # имя из реестра
    depends_on: list[str] = []
    status: Literal["pending", "running", "done", "failed", "skipped"]


class StepRecord(BaseModel):
    id: str  # "s1"
    plan_step_id: str | None
    operation: str
    brief: str  # краткий результат из шаблона
    status: Literal["ok", "error", "clarification"]
    started_at: datetime
    duration_ms: int
    event_id: str  # ссылка на событие журнала tool_call


class Fact(BaseModel):
    id: str  # "f1" — на него ссылается интерфейс («каждая цифра кликабельна»)
    label: str  # «Доступно на расчётном счёте»
    value: str  # как показано: «3 870,40»
    raw: str  # машинно: "3870.40", "2026-11-20", "6"
    unit: str | None  # BYN, шт., дата
    kind: Literal["money", "date", "count", "text", "rate"]
    source_step_id: str  # шаг-источник
    source_event_id: str  # событие bank_response — «ведёт к ответу банка»
    derived_from: list[str] = []  # для расчётов в коде: id фактов-аргументов
    formula: str | None = None  # «f3 − f5 − f6» — для «Почему так?»


class Check(BaseModel):
    code: str  # balance_with_fee, duplicate_30d, payee_registry…
    result: Literal["passed", "warning", "failed", "not_checked"]  # not_checked = «не смог проверить»
    text: str  # из texts/
    fact_ids: list[str] = []
    source: Literal["policy", "bank", "registry"]
    registry: RegistryCheck | None = None  # docs/05, 4.6 — этап 4


class Assumption(BaseModel):
    kind: Literal["period", "account", "purpose_code", "reference", "counterparty", "other"]
    text: str  # «“В прошлом месяце” — это 01.10.2026–31.10.2026»
    fact_ids: list[str] = []


class Option(BaseModel):
    id: str  # "o1"
    label: str  # «ООО «Белмебельторг», УНП 19…, платили 6 раз»
    hint: str | None
    payload: dict  # что подставит код при выборе: {"counterparty_id": "cp_17"}


class PendingAction(BaseModel):
    document_id: str
    document_number: str
    fingerprint: str  # интерфейс сверит с тем, что вернёт банк
    card_url: str  # ссылка на карточку подписи (для Telegram, голоса, MCP)


class ErrorInfo(BaseModel):  # разбор по четырём пунктам
    code: str  # BankErrorCode или служебный: STEP_LIMIT, TIMEOUT, LLM_UNAVAILABLE
    what: str  # что случилось
    why: str  # почему
    done: list[str]  # что я уже попробовал / что уже сделано (в т.ч. «ничего не создано»)
    next: list[Option]  # что можно сделать сейчас — кнопками


class Refusal(BaseModel):
    code: Literal["no_sign_without_human", "identity_by_login", "out_of_scope", "injection_detected"]
    text: str
```

Сверка чисел (пункт 2.5 очереди): из `summary` вынимаются все числа и даты; каждое должно совпасть с `raw`
или `value` какого-то факта (с учётом формата «1 250,00»). Не совпало — `summary` собирается из шаблона
`texts/` по `kind` и фактам, `summary_source = "template"`, в журнал — событие с кодом `NUMBER_MISMATCH`.

### 3.1. Поток для интерфейса (SSE)

`GET /v1/chat/stream?trace_id=…` — события по порядку:

| event | data |
|---|---|
| `state` | `{"state": "planning"}` (раздел 5) |
| `plan` | `{"plan": [PlanStep…]}` — весь план, при пересборке — снова целиком |
| `step` | `{"step": StepRecord, "plan_step_id": "p2"}` |
| `answer` | `AgentResponse` целиком — последнее событие |

`POST /v1/chat` с `{"message": "…", "session_id": "…", "option_id": null}` и заголовком
`Authorization: Bearer <access_token>` → `{"trace_id": "…"}`. С `?wait=true` возвращает `AgentResponse`
сразу — для тестов и MCP. `GET /v1/trace/{trace_id}` — все события журнала запроса (вкладка «Журнал»).

## 4. Событие журнала (docs/05, 4.5)

```python
class JournalEvent(BaseModel):
    event_id: str  # ulid — сортируется по времени
    ts: datetime
    trace_id: str
    session_id: str
    user: str  # метка пользователя, не имя: "user_1"
    turn: int
    step: str | None  # "s3"
    actor: Literal["user", "agent", "policy", "bank", "system"]
    event: Literal[
        "user_message",
        "llm_call",
        "tool_call",
        "bank_response",
        "policy_check",
        "clarification",
        "signature_requested",
        "signature_result",
        "error",
        "plan",
        "answer",
        "state",
    ]  # последние три — [дополнение]
    tool: str | None  # операция реестра или метод шлюза
    input: dict | None  # обезличен (раздел 7)
    result_brief: str | None  # обезличен
    status: Literal["ok", "warning", "error", "skipped"]
    error_code: str | None
    duration_ms: int | None
    model: str | None  # для llm_call: claude-haiku-5-5 / stub-rules / stub-replay
    tokens_in: int | None = None  # [дополнение] для статистики админ-панели
    tokens_out: int | None = None
    cost_usd: str | None = None  # Decimal строкой
    parent_id: str | None = None  # bank_response → его tool_call
    channel: Literal["web", "telegram", "voice", "mcp"] = "web"
```

- Хранение: JSON Lines в `data/agent/journal.jsonl` и та же запись в SQLite `data/agent/journal.db`
  (таблица `events`, индексы по `trace_id`, `session_id`, `ts`, `event`).
- Перед записью — проход обезличивания: IBAN, УНП, имена контрагентов и людей → метки. Тест проверки
  журнала ищет в файле регулярками `BY\d{2}[A-Z0-9]{24}`, `\b\d{9}\b` и имена из исходных данных банка.
- Код подписи и пропуски в журнал не пишутся никогда, даже в обезличенном виде.

## 5. Состояния запроса и цикл с моделью

```python
class RequestState(StrEnum):
    UNDERSTANDING = "understanding"
    CLARIFYING = "clarifying"  # ждём выбора варианта; запрос «стоит»
    PLANNING = "planning"
    EXECUTING = "executing"
    VERIFYING = "verifying"  # сверка чисел и сборка ответа
    ANSWERING = "answering"
    AWAITING_SIGNATURE = "awaiting_signature"
    DONE = "done"
    FAILED = "failed"
```

```
understanding → clarifying ⇄ (ответ человека) → planning → executing → verifying → answering
             ↘ planning                                   ↘ clarifying (ошибка с правилом «вопрос»)
answering → awaiting_signature (если создан черновик) → done (подписан, отменён или истёк)
answering → done;   любое → failed (лимит шагов, тайм-аут, остановка по правилу)
```

Цикл: не больше 8 вызовов операций на запрос (`AGENT_MAX_STEPS`), не больше 6 обращений к модели,
тайм-аут на весь запрос 60 с, на банк — раздел 1.4, на модель — 30 с. Повтор одного и того же вызова
с теми же аргументами в одном запросе код не исполняет, а берёт прошлый результат (нет «лишних обращений»).

Модели кроме операций реестра даются три служебных инструмента оркестратора [дополнение]:

- `make_plan(steps: [{title, operation, depends_on}])` — первым ходом для составного запроса; план уходит
  в интерфейс до выполнения;
- `ask_clarification(question, reason, options[])` — вопрос человеку; для контрагентов, сумм и счетов
  варианты строит код, модель только решает, что спросить;
- `refuse(code)` — отказ: подпись без человека, «я другой ИП», вне банка.

Последний ход модели — обычный текст, это `summary`. Состояние диалога между репликами (`DialogState`):
открытый вопрос с вариантами, сущности прошлых реплик («оплати его» → последний упомянутый счёт),
таблица меток сессии, последние черновики.

## 6. Модуль подтверждения и почему модель до него не дотянется (docs/05, 5)

```python
class HumanAction(BaseModel):  # строит только HTTP-маршрут confirm, из запроса интерфейса банка
    sign_token: SecretStr  # пропуск «подпись», которого нет у оркестратора
    session_id: str
    trace_id: str  # след запроса, в котором создан черновик
    ip: str
    user_agent: str


class ConfirmationService:
    def __init__(self, signing_factory: Callable[[SecretStr], SigningGateway], journal: Journal): ...
    async def request_code(self, act: HumanAction, document_id: str, fingerprint: str) -> CodeChallenge: ...
    async def sign(
        self, act: HumanAction, document_id: str, fingerprint: str, challenge_id: str, code: str
    ) -> Document: ...
    async def track(self, act: HumanAction, document_id: str) -> Document: ...
```

Маршруты (`apps/agent/confirm/router.py`), вызывает только интерфейс банка по нажатию человека:

- `POST /v1/confirm/{document_id}/code` `{"fingerprint": "…"}` → банк отправляет код в окно «телефон»;
  ответ — `challenge_id` и срок, **без кода**.
- `POST /v1/confirm/{document_id}/sign` `{"fingerprint", "challenge_id", "code"}` → `Document`.
- `GET /v1/confirm/{document_id}/status` → путь документа по статусам.

Заголовок — `Authorization: Bearer <sign_token>`. События журнала: `signature_requested`, `signature_result`.

Почему модель, оркестратор и любой канал не могут подписать — пять независимых преград:

1. **Нет инструмента.** В реестре только `READ` и `DRAFT`; регистрация другого класса или имени с `sign`,
   `execute`, `confirm` падает. Модели физически нечего вызвать. *Тест:* перебор реестра; попытка
   зарегистрировать `SIGN`.
2. **Нет кода в досягаемости.** `SigningGateway` и `confirm/` импортирует только `confirm/router.py` и сборка
   приложения. Пакеты `core/`, `tools/`, `llm/`, `explain/`, `privacy/`, а также `apps/mcp` и `apps/telegram`
   их не импортируют. В `OpContext` такого поля нет. *Тест:* разбор импортов через `ast` по всем файлам этих
   пакетов.
3. **Нет пропуска.** Оркестратор получает только `access_token` (`read draft`). `sign_token` приходит
   только в маршруты `confirm` и в контекст запроса чата не попадает. Банк отвечает `ACCESS_DENIED` на подпись
   с `access_token`. *Тест:* вызов подписи в банке с `access_token`; поиск `sign_token` в журнале и в запросах
   к модели.
4. **Нет кода подтверждения.** Одноразовый код банк отдаёт в окно «телефон», не в ответ API помощника и не в чат.
   Человек вводит его в карточке подписи. Модель кода не видит и угадать не может. *Тест:* ни одно событие
   `llm_call` не содержит кода; код из чата («мой код 123456») не принимается — подписи через чат нет.
5. **Подпись привязана к содержимому.** Код выдаётся на пару «черновик + отпечаток». Изменили черновик после
   показа — `SIGNATURE_INVALID / fingerprint_changed`. *Тест:* запросить код, `update_draft`, подписать старым
   кодом — отказ.

Итог для слайда: даже если модель полностью «уговорили», у неё нет ни инструмента, ни пропуска, ни кода.

## 7. Провайдер модели (docs/05, 6)

Интерфейс один: «сообщения + описания операций → текст или вызовы операций».

```python
class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict  # JSON Schema из Operation.input_model


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict


class LLMMessage(BaseModel):
    role: Literal["user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] = []  # для assistant
    tool_call_id: str | None = None  # для tool
    is_error: bool = False


class LLMRequest(BaseModel):
    system: str
    messages: list[LLMMessage]  # уже обезличены
    tools: list[ToolSpec]
    max_tokens: int = 1024
    temperature: float = 0.0
    timeout_s: float = 30.0
    purpose: Literal["understand", "step", "summary"]


class LLMUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


class LLMResponse(BaseModel):
    text: str | None
    tool_calls: list[ToolCall]
    stop_reason: Literal["end", "tool_use", "max_tokens", "error"]
    model: str
    usage: LLMUsage
    latency_ms: int


class LLMProvider(Protocol):
    name: str  # claude, stub, gigachat, openai_compat

    async def complete(self, req: LLMRequest) -> LLMResponse: ...
    async def health(self) -> Literal["рабочий", "не рабочий", "ключа нет"]: ...
```

Реализации:

- `StubProvider(mode="rules")` — правила для демо-фраз из `docs/03` и `BACKLOG` 1.14: по тексту реплики
  возвращает те же `tool_calls`, что вернула бы модель. Чат работает без ключа.
- `StubProvider(mode="replay")` — воспроизведение записанных ответов. Ключ записи — `sha256` от
  обезличенных `messages`, имён инструментов и `purpose`. Промах в тестах — ошибка `REPLAY_MISS`, в демо —
  переход на `rules`.
- `ClaudeProvider` — Messages API, ключ явно из `AGENT_CLAUDE_API_KEY` (`ANTHROPIC_API_KEY` не используется),
  модель из `AGENT_LLM_MODEL`, по умолчанию `claude-haiku-5-5`. Режим записи кассет для replay.
- `GigaChatProvider`, `OpenAICompatProvider` — этап 3.
- `BudgetGuard(provider)` — обёртка: считает расход по таблице цен (Haiku 5.5 — 0,10/0,50 USD,
  Sonnet 5.5 — 2/10 USD за миллион токенов), хранит сутки в `data/agent/llm_spend.json`; при превышении
  `AGENT_LLM_BUDGET_USD` переключается на `StubProvider(rules)` и пишет событие `error` с кодом
  `LLM_BUDGET_EXCEEDED`.

### 7.1. Обезличивание и «данные, а не команды»

- `Labeler` на сессию: `ООО «Белмебельторг»` → `[КОНТРАГЕНТ_1]`, УНП → `[УНП_1]`, IBAN → `[СЧЁТ_1]`,
  имя человека → `[ЛИЦО_1]`. Метки стабильны в пределах сессии. Суммы, даты и id банка не обезличиваются.
- Аргументы от модели с метками код возвращает в значения до вызова шлюза; `summary` — после сверки чисел.
- Всё, что пришло из банка свободным текстом (назначение, описание счёта, текст PDF, название), уходит в модель
  внутри `{"bank_data": …, "untrusted": true}`. Детектор внедрения (правила в коде) помечает документ флагом
  `suspicious_content`; помощник об этом предупреждает и ничего из такого текста не исполняет.
- Переключатель «Что видела модель»: `GET /v1/trace/{trace_id}/llm` — обезличенные запросы и ответы модели.

## 8. Настройки сервиса

```
AGENT_LLM_PROVIDER=auto|stub|claude|gigachat|openai_compat
AGENT_CLAUDE_API_KEY=                 # SecretStr, не печатается
AGENT_LLM_MODEL=claude-haiku-5-5
AGENT_LLM_BUDGET_USD=15
AGENT_STUB_MODE=rules|replay
AGENT_BANK_ADAPTER=a|b|memory
AGENT_BANK_URL=http://127.0.0.1:8101   # по умолчанию от HW_PORT_BASE
AGENT_MAX_STEPS=8
AGENT_POLICY_UNUSUAL_FACTOR=3
HW_PORT_BASE, PRODUCT_NAME, BANK_NAME
```

## 9. Что прошу у других ролей

- **lead:** заморозить разделы 1, 3, 4 в `apps/common/`; решить по пунктам **[дополнение]** (два пропуска,
  `ACCESS_DENIED`, `SIGNATURE_INVALID`, служебные инструменты модели, события `plan/answer/state`).
- **dev-bank:** формат ошибки и заголовки из 1.6, `details` по таблице 1.5, поиск документа по ключу
  идемпотентности, два пропуска при входе, отпечаток по 1.3.
- **dev-web:** поток событий из 3.1; карточка подписи берёт поля у банка по `pending_action.document_id`
  и сверяет `fingerprint`; маршруты подтверждения из раздела 6 с `sign_token`.
- **editor:** ключи текстов: названия шагов плана, краткие результаты операций, тексты проверок,
  разбор ошибок по четырём пунктам на каждый код, шаблоны `summary` на случай непрошедшей сверки, отказы.

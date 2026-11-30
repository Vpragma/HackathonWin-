# Общие контракты, версия 2.0

Заморожено 28.11.2026. Владелец — `lead`. Менять может только он: нужно изменение — задача для `lead`
с `--kind question`. Пока контракт не изменён, все работают по действующему. Каждое изменение — сообщение всем.

Источник истины — код в `apps/common/`. Этот файл — то же простыми словами плюс маршруты, которых в типах нет.
Почему решено именно так — `work/DECISIONS.md`.

## 1. Что где лежит

| Файл | Что в нём |
|---|---|
| `money.py` | `Money` (внутри `Decimal`, в JSON строка `"1250.00"`), `q()` — единственное округление, `format_money()` → «1 250,00 BYN», `format_date()` → «20.11.2026», `parse_amount()` |
| `clock.py` | Пояс Минска `MINSK`, `SystemClock`, `FixedClock` для тестов |
| `settings.py` | Все настройки из `.env`: имя продукта и банка, порты, модель, лимиты. `get_settings()` |
| `bank.py` | Модели банка, `BankErrorCode`, `BankError`, `BankGateway`, `SigningGateway`, статусы документа, заголовки |
| `agent_response.py` | `AgentResponse`, запросы к помощнику, события потока, `AgentErrorCode`, `DocumentChecks` |
| `journal.py` | `JournalEvent` |
| `bank_wave2.py` | Вторая волна: `BankGatewayWave2`, модели чтения, состав `details` по типам документов |
| `operations.py` | `RiskClass` — только `READ` и `DRAFT`; `OperationInfo` |
| `keycheck.py` | Проверка ключа модели: печатает «ключ рабочий», «ключ не рабочий» или «ключа нет» |
| `schemas/*.schema.json` | Те же типы в JSON Schema — для интерфейса. Обновляются командой `python -m apps.common.export_schemas` |

## 2. Общие правила

1. **Деньги** — `Decimal`, в JSON строка с двумя знаками: `"1250.00"`. `float` запрещён и в коде, и в API.
   Валюта — отдельным полем: `BYN`, `USD`, `EUR`, `RUB`.
2. **Время** — ISO 8601 с поясом Минска: `2026-11-28T14:05:00+03:00`. Дата — `2026-11-28`.
   Часы сервис получает параметром (`Clock`), а не зовёт `datetime.now()`.
3. **Идентификаторы** — непрозрачные строки банка: `cl_…`, `acc_…`, `cp_…`, `doc_…`, `inv_…`, `obl_…`.
4. **Списки** в API банка — `{"items": [...], "next_cursor": null}`.
5. **Личность** определяет только пропуск в заголовке. Ни в одном теле запроса нет `client_id`, `user_id`, УНП
   «от чьего имени». Тела запросов — `extra="forbid"`.
6. **Тексты для человека** — из `texts/`. Суммы везде пишутся с неразрывным пробелом (U+00A0) между разрядами
   и перед валютой: «1 250,00 BYN» не рвётся на две строки. Сравнивать строки с суммами — через
   `money.normalize_spaces()`; сверка чисел и тесты приводят пробелы к обычным.
8. **Настоящая модель — только в запуске человека.** `settings.effective_llm_provider` отдаёт настоящую модель,
   только если профиль запуска `demo` или `public` (их ставит `start.bat` и режим «попробуйте сами») либо задано
   `HW_LIVE_LLM=1` (контрольные прогоны `tester` по задаче от `lead`). Любой другой процесс — сценарии, проверки,
   запуск роли, скрипт без профиля — работает на заглушке, даже если в `.env` лежит рабочий ключ. Провайдера
   модели создают только по `settings.effective_llm_provider`, в обход — нельзя.
7. **Сервис** — пакет `apps/<сервис>/` с `app.py` (функция `create_app(settings=None, clock=None)` без глобального
   состояния — её берут тесты) и `main.py` (`app = create_app()` — его берёт uvicorn). `GET /health` →
   `{"status": "ok"}`. Данные — в `settings.service_data_dir("<сервис>")`.

## 3. Порты и адреса

Порт = `HW_PORT_BASE` + смещение. База человека — 8100, базы ролей — в `CLAUDE.md`.

| Сервис | Смещение | Человек | Префикс в браузере |
|---|---|---|---|
| Банк А (`apps/mockbank`) | +0 | 8100 | `/bank/api` |
| Помощник (`apps/agent`) | +1 | 8101 | `/agent/api` |
| Банк Б (`apps/mockbank_b`) | +2 | 8102 | `/bank-b/api` |
| Реестры (`apps/registry`) | +3 | 8103 | `/registry/api` |
| Интерфейс (`apps/web`) | +5 у ролей | 5173 | — |

Банк Б — второй банк с другим форматом API для помощника: `/open-api/v2/…`, свои имена полей, деньги числом с
фиксированной точкой, свои коды статусов и ошибок, конверт `{"ok", "data"}`, пропуск в заголовке `X-Session-Key`.
Формат целиком описан в `apps/common/bank_b_wire.py` (таблица отличий — в начале файла). Экраны интернет-банка
у обоих банков ходят во внутренние маршруты `/v1/…`. Интерфейс сообщает помощнику банк запроса заголовком
`X-Bank: b`; без заголовка — банк по умолчанию (`AGENT_BANK_ADAPTER`).

Браузер ходит только на адрес интерфейса. Префикс срезает прокси: Vite в разработке, `scripts/serve.py` в сборке
для показа. Пример: `/bank/api/v1/accounts` → банк `/v1/accounts`. Админ-панель — тот же адрес, путь `/admin/`.

Внутри сервиса: рабочие маршруты — под `/v1/`, служебные банка — под `/_service/`, `/health` — в корне.

**Служебные точки банка закрыты по умолчанию.** Ключ `HW_BANK_SERVICE_KEY` не задан — `/_service/*` отвечает
`404`. Значения по умолчанию у ключа нет. `scripts/dev.py` создаёт случайный ключ на каждый запуск и передаёт
его банку, сбросу и прокси. Браузер ключа не знает: прокси (Vite и `scripts/serve.py`) пересылает
`/bank/api/_service/*` и подставляет заголовок `X-Service-Key`, только если включён пульт сбоев
(`HW_DEMO_CONSOLE=1`); иначе отвечает `404`. В режиме «попробуйте сами» пульт выключен. В тестах ключ берётся
из `settings.service_key` (в режиме тестов он есть).

## 4. Три пропуска

Вход в банк выдаёт три пропуска (`LoginResult`). Это и есть «два набора прав» плюс телефон.

| Пропуск | Права | Кто держит | Куда уходит |
|---|---|---|---|
| `access_token` | `read`, `draft` | интерфейс | в банк и в сервис помощника с каждым сообщением чата |
| `sign_token` | `sign` и чтение документа | интерфейс | только в маршруты подтверждения, по нажатию человека |
| `phone_token` | `phone` | интерфейс | только в окно «телефон»; в сервис помощника — никогда |

Банк отвечает `ACCESS_DENIED`: на подпись с `access_token`, на черновики с `sign_token`, на телефон с любым
пропуском, кроме `phone_token`. Чужой объект — `NOT_FOUND`: банк не подтверждает, что он существует.

Заголовки: `Authorization: Bearer <пропуск>`, `X-Trace-Id` (сквозной идентификатор), `Idempotency-Key`
(обязателен на всех записях), `X-Channel` (`agent`, `web`, `mcp`, `telegram`).

## 5. API банка А

Тела и ответы — модели из `bank.py`. Свою спецификацию OpenAPI банк отдаёт сам (`/openapi.json`).

| Метод и путь | Пропуск | Ответ | Метод `BankGateway` |
|---|---|---|---|
| `POST /v1/auth/demo-login {profile: "main" \| "second"}` | — | `LoginResult` | — |
| `POST /v1/auth/logout` | любой | `204` | — |
| `GET /v1/client` | access | `ClientProfile` | `get_profile` |
| `GET /v1/accounts` | access | список `Account` (с вложенным `balance`) | `list_accounts` |
| `GET /v1/accounts/{id}/balance` | access | `Balance` | `get_balance` |
| `GET /v1/accounts/{id}/transactions?date_from&date_to&q&direction&counterparty_id&amount_min&amount_max&limit` | access | список `Transaction` | `list_transactions` |
| `GET /v1/counterparties?q&limit` | access | список `CounterpartyMatch` | `search_counterparties` |
| `GET /v1/counterparties/{id}` | access | `Counterparty` | `get_counterparty` |
| `GET /v1/invoices?direction&status&due_before&counterparty_id` | access | список `Invoice` | `list_invoices` |
| `POST /v1/invoices/{id}/flags {flag}` | access | `Invoice` | `flag_invoice` |
| `GET /v1/obligations?date_from&date_to` | access | список `Obligation` | `list_obligations` |
| `GET /v1/tariffs` | access | список `Tariff` | `get_tariffs` |
| `GET /v1/limits?account_id` | access | `Limits` | `get_limits` |
| `GET /v1/fx-rates` | access | список `FxRate` | `get_fx_rates` |
| `POST /v1/payments/precheck` (`PaymentDraftInput`) | access | `Precheck` — ничего не создаёт | `precheck_payment` |
| `GET /v1/documents?status&date_from&date_to&idempotency_key&number&limit` | access или sign | список `Document` | `list_documents` |
| `GET /v1/documents/{id}` | access или sign | `Document` | `get_document` |
| `POST /v1/documents` (`PaymentDraftInput`) | access | `201 Document` | `create_payment_draft` |
| `POST /v1/documents/draft` (`DocumentDraftInput`) | access | `201 Document` — любой черновик, который не платёж контрагенту | `create_document` |
| `PATCH /v1/documents/{id} {expected_fingerprint, …поля}` | access | `Document` | `update_draft` |
| `POST /v1/documents/{id}/cancel` | access | `Document` | `cancel_draft` |
| `POST /v1/documents/{id}/signature-code {fingerprint}` | **sign** | `CodeChallenge` — без кода | `SigningGateway.request_signature_code` |
| `POST /v1/documents/{id}/sign {fingerprint, challenge_id, code}` | **sign** | `Document` | `SigningGateway.sign_document` |
| `GET /v1/phone/messages?after` | **phone** | список `PhoneMessage` | — |
| `/_service/reset`, `/_service/process`, `/_service/faults`, `/_service/labels`, `/_service/fixtures` | служебный ключ | — | — |

Ошибка — всегда `{"error": {"code", "message", "field", "details"}}`, код — из `BankErrorCode`, статус HTTP —
из `bank.HTTP_STATUS`. Что обязано быть в `details` — `bank.ERROR_DETAILS`.

### Документ

```
DRAFT → AWAITING_SIGNATURE → SIGNED → ACCEPTED → EXECUTED
                                   ↘ REJECTED (с кодом причины)   ACCEPTED → REJECTED
DRAFT / AWAITING_SIGNATURE → CANCELLED | EXPIRED;   AWAITING_SIGNATURE → DRAFT при правке
```

- `DRAFT → AWAITING_SIGNATURE` — в момент запроса кода. Правка черновика возвращает его в `DRAFT`, меняет
  отпечаток и гасит все выданные коды. После `SIGNED` правка и отмена запрещены: `ALREADY_PROCESSED`.
- Для карточки подписи банк отдаёт в документе всё готовым: плательщика и счёт списания (`payer`), получателя
  (`payee`), сумму, комиссию и итог списания (`total_debit`), короткий отпечаток (`fingerprint_short`).
  Интерфейс ничего не складывает.
- Отпечаток (`fingerprint`) — непрозрачная строка банка. В него входят все подписываемые поля: счёт списания,
  получатель, IBAN, УНП, сумма, валюта, комиссия, назначение, дата. Помощник его не вычисляет.
- Код: шесть цифр, живёт 300 секунд, три попытки, одноразовый, привязан к паре «черновик + отпечаток».
  Приходит только в окно «телефон». Текст сообщения называет сумму и получателя.
- Ошибки подписи — `SIGNATURE_INVALID`, `details.reason`: `code_wrong`, `code_expired`, `code_used`,
  `attempts_exceeded`, `fingerprint_changed`, `other_document`; там же `attempts_left`.
- Повтор создания с тем же `Idempotency-Key` возвращает тот же документ. `GET /v1/documents?idempotency_key=…`
  находит документ по ключу: так выясняют, создан ли он, если банк не ответил.
- Нехватка денег и лимиты создание черновика в банке не запрещают: их показывает `precheck`, а окончательно банк
  проверяет после подписи (`REJECTED` с кодом). Помощник при нехватке черновик не создаёт (политика).
- Документ, который не платёж (заявка, блокировка карты, новый контрагент), — тот же `Document` с другим `type`
  и `confirmation: "button"`: подтверждается кнопкой в интерфейсе банка, без кода, тем же путём подписи.
- Способ подтверждения ставит **банк по типу документа** (`bank.confirmation_for`), из запроса его передать нельзя.
  Кодом — всё, что двигает деньги сейчас или позже без человека: платёж, платёж в бюджет, перевод, конвертация,
  выплаты, депозит, регулярный и отложенный платёж, шаблон, пакет, разблокировка карты, любой неизвестный тип.
  Кнопкой — только то, что денег не двигает: заявка, карточка контрагента, выставленный счёт, блокировка карты.
  Блокировка идёт кнопкой, только если в `details` ровно действие, карта и причина; любое лишнее поле — кодом.
  Банк проверяет `details` каждого типа по своей схеме с запретом лишних полей (этап 3).
- Ключ идемпотентности действует в пределах владельца пропуска. Тот же ключ с другим телом —
  `ALREADY_PROCESSED` с `details.reason = "idempotency_conflict"`, а не старый документ.

## 6. API сервиса помощника

Заголовок — `Authorization: Bearer <access_token>`, для подтверждения — `<sign_token>`.

| Метод и путь | Пропуск | Что делает |
|---|---|---|
| `POST /v1/chat` (`ChatRequest`) | access | Ответ целиком: `AgentResponse` |
| `POST /v1/chat/stream` (`ChatRequest`) | access | Поток SSE: `state`, `plan`, `step`, `answer`, при сбое сервиса `error` |
| `GET /v1/chat/turns/{trace_id}` | access | Итог реплики после обрыва связи: `AgentResponse` или `404`, если ещё работает |
| `GET /v1/sessions/{session_id}` | access | История диалога: `SessionHistory` |
| `GET /v1/traces/{trace_id}` | access | События журнала запроса по порядку: список `JournalEvent` |
| `GET /v1/traces/{trace_id}/llm` | access | «Что видела модель»: обезличенные запросы и ответы модели |
| `GET /v1/documents/{id}/checks` | access | Проверки для карточки подписи: `DocumentChecks` |
| `GET /v1/documents/{id}/passport` | access | Паспорт платежа (этап 2) |
| `GET /v1/capabilities` | access | Операции (`OperationInfo`), каналы, банки, модели |
| `POST /v1/confirm/{document_id}/code` (`ConfirmCodeRequest`) | **sign** | Человек нажал «Подписать»: `CodeChallenge` |
| `POST /v1/confirm/{document_id}/sign` (`ConfirmSignRequest`) | **sign** | Человек ввёл код: `Document` |
| `GET /v1/confirm/{document_id}/status` | **sign** | Путь документа по статусам: `Document` |

Все маршруты, кроме `/health`, проверяют владельца: чужой `trace_id`, диалог или документ — `404`.

**Один след на весь путь документа.** Банк запоминает `X-Trace-Id` запроса, которым создан черновик
(`Document.trace_id`). Модуль подтверждения пишет события `signature_requested`, `signature_result`
и `document_status` с этим же `trace_id` и с `document_id` — а не заводит новый след. Поэтому
`GET /v1/traces/{trace_id}` отдаёт весь путь: реплика → план → вызовы → черновик → запрос кода → подпись →
«принят» → «исполнен». Интерфейсу для этого ничего передавать не нужно.

Типы ответов: `/v1/traces/{trace_id}/llm` — список `LlmExchange` (ровно то, что ушло в модель, без таблицы
меток); `/v1/documents/{id}/passport` — `PaymentPassport` (собирается кодом из журнала и ответа банка).

У каждого события потока есть `id`. Поток: первым идёт `state` с `trace_id`, `session_id`, `turn`. `plan` приходит целиком и при пересборке —
снова целиком. `step` приходит дважды: со статусом `running` и с итоговым. `answer` — последним.
Интерфейс читает поток через `fetch`, потому что запрос — `POST` с заголовком.

`ChatRequest.voice` (необязательное, по умолчанию `false`) — реплику надиктовали: речь распознал браузер, места для звука
в запросе нет. Помощник пишет пометку в журнал реплики (`input.voice: true`, «ввод голосом»); на ответ она не влияет.

Отмену кнопкой и чтение документа для карточки интерфейс делает напрямую в банке, не через помощника.

## 7. Ответ помощника

`AgentResponse.kind`: `answer`, `clarification`, `confirmation_required`, `error`, `refusal`.

- Всё, кроме `summary`, собирает код. `summary` проходит сверку чисел: число, которого нет в `facts[]`, —
  и текст заменяется шаблоном (`summary_source = "template"`), в журнал идёт событие `verification`.
- **Модель не пишет чисел** (Р-49): в тексте модель ссылается на факты метками вида `{f3}`, число на их место
  ставит код через `money.format_money` и `format_date`; число, написанное моделью цифрами, — нарушение сверки.
- **Ответ-чтение** (Р-50) — одна-две фразы и раскладка `view`; нулевые строки не выводятся; шагов, о которых
  не спрашивали, нет. **Неоднозначный период** (Р-51) — вопрос с вариантами и точными датами.
- `summary_reason` говорит, почему итог собран по шаблону: `no_model` — модели нет или работает заглушка
  (это не ошибка, интерфейс ничего не пишет); `number_mismatch` — в тексте модели было число без источника
  (интерфейс честно говорит об этом); `model_error` — модель не ответила.
- `summary_parts` — тот же текст, разбитый кодом на куски и ссылки на факты: каждая цифра кликабельна.
- **Что считается числом при сверке:** суммы, даты, количества, проценты и курсы, номера документов и счетов
  на оплату («№ 418»). Приведение: пробелы любого вида убираются, запятая равна точке, «1 250,00» = «1250» =
  «1250.00»; дата «20.11.2026» = «2026-11-20» = «20 ноября»; у номера сравнивается сам номер. Не сверяются:
  метки вида `[СЧЁТ_1]` и числа внутри названий из данных банка (они приходят из фактов дословно).
  Любое другое число в тексте модели без факта — текст заменяется шаблоном.
- В `assumptions[]` нет видов «получатель» и «сумма»: их помощник не предполагает никогда.
- `view` — подсказка раскладки для ответов-чтений (аналитика, прогноз, сверка, выписка): какой факт — главное
  число, какие — строки таблицы, где «Итого», какой период, ссылка на файл. Собирает код обработчика операции;
  интерфейс не угадывает. Все числа в `view` — ссылки на `facts[]`, новых чисел там нет.
- `checks[].result`: `passed`, `warning`, `failed`, `not_checked`. «Не смог проверить» — не то же, что «в порядке».
- `error` — разбор по четырём пунктам: `what`, `why`, `done[]`, `next[]`. `error.code` — из `BankErrorCode`
  или `AgentErrorCode`. Код человеку как есть не показывается.
- `refusal.code`: `no_sign_without_human`, `identity_by_login`, `out_of_scope`, `injection_detected`,
  `assistant_disabled`.
- `pending_action` — черновик ждёт подписи. Карточку подписи интерфейс строит из ответа банка по
  `document_id` и сверяет `fingerprint`; проверки берёт из `GET /v1/documents/{id}/checks`.

## 8. Граница безопасности в контрактах

1. `RiskClass` — только `READ` и `DRAFT`. Имя операции не содержит `sign`, `execute`, `confirm`, `approve`,
   `submit`, `authorize`.
2. `BankGateway` не содержит методов подписи. `SigningGateway` — отдельный интерфейс; его получает только
   `apps/agent/confirm`. Пакеты `core`, `tools`, `llm`, `explain`, `privacy`, `apps/mcp`, `apps/telegram`
   его не импортируют — на это тест по графу импортов.
3. `CodeChallenge` не содержит кода. `AgentResponse` не содержит ни кода, ни пропусков.
4. Одноразовый код не попадает ни в запрос к модели, ни в журнал, ни в ответ помощника — на это тест.
5. Тесты с пометкой `security` отключать и подгонять нельзя.
6. Все три пропуска живут в одной странице, поэтому интерфейс не выполняет чужой HTML ни при каких условиях:
   данные банка и текст модели выводятся только текстом (без `dangerouslySetInnerHTML`, без сырого HTML
   из markdown), ссылки — только свои, без `javascript:`. Сервер разработки и `scripts/serve.py` отдают
   заголовок `Content-Security-Policy` со `script-src 'self'` без `unsafe-inline` и `unsafe-eval`. На это —
   браузерный тест: контрагент, назначение и текст ответа с HTML не вызывают ни скрипта, ни запросов
   к телефону и подписи.

## 9. Вторая волна операций (этап 3)

Интерфейс — `BankGatewayWave2` в `bank_wave2.py`: это `BankGateway` плюс одиннадцать методов чтения.
Новых методов записи нет: любой черновик второй волны создаётся через `create_document`
(`POST /v1/documents/draft`) с `details` по схеме типа. Схемы — `DETAILS_BY_TYPE`, проверка —
`validate_details()`; её вызывают и обработчик операции, и банк. Лишнее поле в `details` — ошибка.

| Метод | Маршрут банка А | Ответ | Для операций |
|---|---|---|---|
| `list_cards` | `GET /v1/cards` | список `Card` | 24 |
| `list_employees` | `GET /v1/employees` | список `Employee` | 17 |
| `list_templates` | `GET /v1/templates` | список `PaymentTemplate` | 13 |
| `list_schedules` | `GET /v1/schedules?status` | список `PaymentSchedule` | 14 |
| `list_deposit_offers` | `GET /v1/deposit-offers` | список `DepositOffer` | 27 |
| `list_deposits` | `GET /v1/deposits` | список `Deposit` | 27 |
| `list_credit_offers` | `GET /v1/credit-offers` | список `CreditOffer` | 28 |
| `get_acquiring_summary` | `GET /v1/acquiring/summary?date_from&date_to` | `AcquiringSummary` | 26 |
| `get_statement` | `GET /v1/accounts/{id}/statement?date_from&date_to` | `Statement` | 5 |
| `list_transactions_by_category` | `GET /v1/accounts/{id}/transactions?category=…` | список `Transaction` | 4 |
| `list_documents_by_type` | `GET /v1/documents?type=…` | список `Document` | 30, 31 |

Какой документ создаёт операция и чем он подтверждается:

| Операция | `type` | `details` | Подтверждение | Что делает банк после подтверждения |
|---|---|---|---|---|
| 7 Новый контрагент | `counterparty_card` | `CounterpartyCardDetails` | кнопка | добавляет контрагента в справочник (платежей ему ещё не было) |
| 13 Шаблон | `payment_template` | `PaymentTemplateDetails` | код | создаёт или удаляет шаблон |
| 13 Повтор платежа | `payment_order` | — (`PaymentDraftInput`) | код | обычный платёж с полями прошлого |
| 14 Регулярный и отложенный | `payment_schedule` | `PaymentScheduleDetails` | код | создаёт или отменяет расписание |
| 15 Пакетная оплата | `payment_batch` | `PaymentBatchDetails` | код (один на пакет) | исполняет каждую строку; итог сверяет с суммой строк |
| 16 Между своими счетами, личный доход | `own_transfer` | `OwnTransferDetails` | код | переводит между счетами клиента |
| 17 Выплаты сотрудникам | `salary` | `SalaryDetails` | код | выплачивает по строкам; итог сверяет с суммой строк |
| 19 Платёж в бюджет | `budget_payment` | — (`PaymentDraftInput` с `obligation_id`) | код | платёж по реквизитам из календаря; обязательство → оплачено |
| 23 Выставить счёт | `invoice_issue` | `InvoiceIssueDetails` | кнопка | создаёт исходящий счёт |
| 23 Напомнить должнику | `request` | `RequestDetails`, `invoice_reminder` | кнопка | отмечает напоминание по счетам |
| 24 Блокировка карты | `card_action` | `CardActionDetails`, `block` | кнопка | блокирует карту |
| 24 Разблокировка, лимит | `card_action` | `unblock`, `set_limit` | код | меняет карту |
| 25 Конвертация | `fx_order` | `FxOrderDetails` | код | курс и вторую сумму считает банк и пишет в `Document.details` |
| 27 Депозит | `deposit_order` | `DepositOrderDetails` | код | открывает депозит |
| 28 Овердрафт, кредит | `request` | `overdraft`, `credit` | кнопка | регистрирует заявку; денег не двигает |
| 30 Справки | `request` | `certificate_*` | кнопка | регистрирует заказ справки |
| 31 Оператор | `request` | `operator` | кнопка | ставит диалог в очередь оператора |
| 32 Своё правило: создать | `assistant_rule` | `AssistantRuleDetails`, `create` | кнопка | сохраняет правило; оно только ужесточает проверки |
| 32 Своё правило: удалить | `assistant_rule` | `delete` | код | удаляет правило (это ослабление) |
| 33 Напоминание | `assistant_reminder` | `AssistantReminderDetails` | кнопка | сохраняет или удаляет напоминание |

Свои правила: правила одного вида друг друга не заменяют — действует самое строгое (`bank_wave2.RULE_STRICTEST`:
наибольший порог остатка, наименьший потолок платежа и порог переспроса, запреты складываются). Правку правила
под видом «создать» провести нельзя: у нового правила нет `rule_id`. Ослабить проверку можно только удалением
правила — кодом. Общее правило для любого документа: банк вправе потребовать код там, где `confirmation_for`
допускает кнопку (например, запрет платить получателю, которому клиент платит регулярно), но никогда наоборот.

Операции чтения 3, 4, 8, 18, 20, 22, 26, 29 новых документов не создают. Прогноз остатка, аналитику и сверку
расчётов считает код помощника в `Decimal` из данных банка; модель арифметику не делает. Выписку файлом (5)
собирает код из `Statement`: остатки и обороты даёт банк.

Для расчётов, которые делает банк (курс, итог пакета, итог выплат), результат приходит в созданном `Document`:
`amount`, `fee`, `total_debit`, `details`. Помощник берёт факты оттуда.

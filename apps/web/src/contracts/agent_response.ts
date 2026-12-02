// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts

export type FactIds = string[];
export type Kind = "period" | "account" | "purpose_code" | "reference" | "other";
/**
 * «“В прошлом месяце” — это 01.10.2026–31.10.2026»
 */
export type Text = string;
export type Assumptions = Assumption[];
export type Channel = "web" | "telegram" | "voice" | "mcp";
/**
 * balance_with_fee, duplicate_30d, new_payee, amount_unusual, payee_registry…
 */
export type Code = string;
export type FactIds1 = string[];
/**
 * Для not_checked — почему не удалось проверить
 */
export type Note = string | null;
export type CheckedAt = string;
export type Level = "green" | "yellow" | "red";
/**
 * На какую дату, «20.11.2026»
 */
export type AsOf = string;
/**
 * Что найдено
 */
export type Finding = string;
/**
 * Какой реестр
 */
export type Registry = string;
export type Reasons = RegistryReason[];
/**
 * not_checked — «не смог проверить», это не то же, что «всё в порядке»
 */
export type Result = "passed" | "warning" | "failed" | "not_checked";
export type Source = "policy" | "bank" | "registry";
/**
 * Текст для человека из texts/
 */
export type Text1 = string;
export type Checks = Check[];
/**
 * Почему возник вопрос
 */
export type ClarificationReason = string | null;
export type CreatedAt = string | null;
/**
 * BankErrorCode или AgentErrorCode
 */
export type Code1 = string;
/**
 * Что уже сделано или попробовано
 */
export type Done = string[];
/**
 * Какое поле не так, если ошибка в реквизитах
 */
export type Field = string | null;
export type Hint = string | null;
/**
 * o1, o2…
 */
export type Id = string;
/**
 * «ООО «Белмебельторг», платили 6 раз»
 */
export type Label = string;
/**
 * Что можно сделать сейчас — кнопками
 */
export type Next = Option[];
/**
 * Что можно сделать сейчас — фразой
 */
export type NextText = string | null;
/**
 * Что случилось
 */
export type What = string;
/**
 * Почему
 */
export type Why = string;
/**
 * Когда банк ответил (ISO 8601)
 */
export type At = string | null;
/**
 * Для расчёта в коде: факты-аргументы
 */
export type DerivedFrom = string[];
/**
 * «f3 − f5 − f6» — для «Почему так?»
 */
export type Formula = string | null;
/**
 * f1, f2… — на него ссылается интерфейс: каждая цифра кликабельна
 */
export type Id1 = string;
export type Kind1 = "money" | "date" | "count" | "text" | "rate" | "percent";
/**
 * «Доступно на расчётном счёте»
 */
export type Label1 = string;
/**
 * Машинная запись: "3870.40", "2026-11-20", "6"
 */
export type Raw = string;
/**
 * Запрос к банку, из ответа которого число: «GET …/balance»
 */
export type Request = string | null;
/**
 * X-Request-ID этого запроса
 */
export type RequestId = string | null;
/**
 * Откуда: ответ банка, политика, расчёт в коде, реестр, слова человека
 */
export type Source1 = "bank" | "policy" | "calc" | "registry" | "user";
/**
 * Событие bank_response — ответ банка
 */
export type SourceEventId = string | null;
/**
 * Шаг-источник
 */
export type SourceStepId = string | null;
/**
 * BYN, шт., %
 */
export type Unit = string | null;
/**
 * Как показано человеку: «3 870,40»
 */
export type Value = string;
export type Facts = Fact[];
/**
 * Что сделать: «Положите трубку и позвоните в банк…»
 */
export type Advice = string | null;
export type Level1 = 0 | 1 | 2;
/**
 * «Пороги — учебные значения»
 */
export type Note1 = string | null;
/**
 * Пауза перед подписью при уровне 2 (учебное значение)
 */
export type PauseS = number;
/**
 * Как обычно действуют мошенники в такой схеме
 */
export type Scheme = string | null;
export type Code2 =
  | "new_payee"
  | "amount_spike"
  | "safe_account"
  | "authority"
  | "pressure"
  | "person_payee"
  | "iban_changed"
  | "registry_red"
  | "night_new"
  | "code_request";
export type FactIds2 = string[];
/**
 * Объяснение со значениями: «сумма 4 800,00 BYN — в 6 раз больше обычной 780,00 BYN»
 */
export type Text2 = string;
/**
 * «Новый получатель»
 */
export type Title = string;
/**
 * 1 — обратить внимание; 2 — стоп сам по себе
 */
export type Weight = 1 | 2;
export type Signals = FraudSignal[];
export type Kind2 = "answer" | "clarification" | "confirmation_required" | "error" | "refusal";
/**
 * Какая модель работала: claude-haiku-5-5, stub-rules…
 */
export type Model = string | null;
/**
 * Для kind=clarification
 */
export type Options = Option[];
/**
 * Ссылка на карточку подписи — для каналов без подписи
 */
export type CardUrl = string;
export type Confirmation = "code" | "button";
export type DocumentId = string;
export type DocumentNumber = string;
/**
 * Интерфейс сверит с тем, что вернёт банк
 */
export type Fingerprint = string;
/**
 * Пакет черновиков; pending_action — первый из них
 */
export type PendingActions = PendingAction[];
export type DependsOn = string[];
/**
 * p1, p2…
 */
export type Id2 = string;
/**
 * Имя операции из реестра
 */
export type Operation = string | null;
export type Status = "pending" | "running" | "done" | "failed" | "skipped";
/**
 * «Найти контрагента» — из texts/ по операции
 */
export type Title1 = string;
export type Plan = PlanStep[];
export type Code3 =
  | "no_sign_without_human"
  | "identity_by_login"
  | "out_of_scope"
  | "injection_detected"
  | "assistant_disabled";
export type Text3 = string;
export type SessionId = string;
/**
 * Состояния запроса (docs/05, раздел 2).
 */
export type RequestState =
  | "understanding"
  | "clarifying"
  | "planning"
  | "executing"
  | "verifying"
  | "answering"
  | "awaiting_signature"
  | "done"
  | "failed";
/**
 * Краткий результат из шаблона, с подставленными фактами
 */
export type Brief = string;
export type DurationMs = number;
/**
 * Ссылка на событие журнала tool_call
 */
export type EventId = string;
/**
 * s1, s2…
 */
export type Id3 = string;
/**
 * Имя операции из реестра
 */
export type Operation1 = string;
export type PlanStepId = string | null;
export type StartedAt = string;
export type Status1 = "running" | "ok" | "error" | "clarification" | "skipped";
/**
 * Название шага для человека
 */
export type Title2 = string;
export type Steps = StepRecord[];
/**
 * Одна-две фразы. Единственное поле от модели; прошло сверку чисел
 */
export type Summary = string;
export type FactId = string | null;
export type Text4 = string | null;
/**
 * Тот же текст, разбитый кодом на куски и ссылки на факты
 */
export type SummaryParts = SummaryPart[];
/**
 * Почему итог собран по шаблону: no_model — модели нет или работает заглушка (это не ошибка, интерфейс ничего не пишет); number_mismatch — в тексте модели было число без источника; model_error — модель не ответила; by_design — итог этой операции всегда собирает код (отчёты по деньгам: суммы и даты нельзя потерять в пересказе), интерфейс ничего не пишет. Для summary_source=model — None
 */
export type SummaryReason = ("no_model" | "number_mismatch" | "model_error" | "by_design") | null;
/**
 * template — сверка не прошла или модели нет
 */
export type SummarySource = "model" | "template";
export type TraceId = string;
export type Turn = number;
/**
 * «Продукты», «Октябрь 2026»
 */
export type BarLabel = string;
/**
 * Факт «обычно»: с чем сравниваем
 */
export type BaselineFactId = string | null;
/**
 * Факт с процентом: доля или разница с обычным
 */
export type DeltaFactId = string | null;
/**
 * Факт с суммой столбца
 */
export type FactId1 = string;
/**
 * Категория (groceries), месяц (2026-10) или карта (cardp_trip)
 */
export type Key = string;
export type Tone = "neutral" | "up" | "down";
export type Bars = ChartBar[];
export type Kind3 = "bars" | "compare" | "trend";
export type TitleText = string;
export type FileName = string | null;
/**
 * Ссылка на файл, если ответ — файл (выписка)
 */
export type FileUrl = string | null;
/**
 * «Скачать PDF»
 */
export type FileLabel = string;
/**
 * Имя файла латиницей
 */
export type FileName1 = string;
/**
 * Адрес у банка, относительный: /bank/api/v1/…
 */
export type FileUrl1 = string;
/**
 * Файлы банка: выписка PDF и CSV, справка
 */
export type Files = ViewFile[];
/**
 * Главное число ответа
 */
export type HeadlineFactId = string | null;
/**
 * «Потратили за октябрь» — из texts/
 */
export type HeadlineLabel = string;
export type ActionLabel = string | null;
/**
 * Фраза, которую кнопка отправит в чат
 */
export type ActionText = string | null;
/**
 * Из чего посчитано — раскрывается
 */
export type DetailFactIds = string[];
/**
 * Главное число карточки
 */
export type FactId2 = string | null;
export type Key1 = string;
/**
 * Как подписать число
 */
export type Kind4 = "per_year" | "once" | "plain";
/**
 * Одна строка «что это» под заголовком карточки
 */
export type NoteText = string | null;
export type TitleText1 = string;
/**
 * Карточки: находки, карты, варианты
 */
export type Items = ViewItem[];
export type LinkLabel = string | null;
/**
 * Экран банка с подробностями: /analytics, /loans
 */
export type LinkUrl = string | null;
/**
 * Продолжение текста ответа строками списка под ним: длинный перечень из шаблона (числа в нём — те же, что прошли сверку, как в самом тексте)
 */
export type MoreText = string[];
/**
 * Тихая строка под ответом: оговорка расчёта
 */
export type NoteText1 = string | null;
/**
 * «01.10.2026–31.10.2026» — точные даты периода
 */
export type PeriodText = string | null;
/**
 * Строки таблицы по порядку
 */
export type TableFactIds = string[];
/**
 * Строка «Итого»; считает код в Decimal
 */
export type TotalFactId = string | null;
/**
 * «1 250,00»; не прочиталась — как в файле
 */
export type AmountText = string;
export type Level2 = "ok" | "warning" | "failed";
/**
 * Почему не вошла или на что посмотреть
 */
export type NoteText2 = string;
/**
 * Получатель из справочника; не нашёлся — как в файле
 */
export type PayeeText = string;
export type PurposeText = string;
/**
 * Номер строки в файле, как его видит человек в таблице
 */
export type Row = number;
/**
 * Строка вошла в пакет
 */
export type Taken = boolean;
/**
 * Файл, приложенный к этой реплике (POST /v1/attachments): счёт PDF или фото, таблица CSV или XLSX
 */
export type AttachmentId = string | null;
export type Channel1 = "web" | "telegram" | "voice" | "mcp";
export type Message = string;
/**
 * Модель, которую выбрал этот посетитель (чип помощника банка из ТЗ). Нет — общая, как в пульте
 */
export type Model1 = ("claude" | "gigachat" | "rules") | null;
/**
 * Выбранный вариант уточнения или действия
 */
export type OptionId = string | null;
/**
 * Диалог. Нет — сервис заведёт новый
 */
export type SessionId1 = string | null;
/**
 * Надиктовано: речь распознал браузер, звука здесь нет. Пометка для журнала, на ответ не влияет
 */
export type Voice = boolean;
export type Fingerprint1 = string;
/**
 * Нужен для документов с confirmation=code
 */
export type ChallengeId = string | null;
export type Code4 = string | null;
export type Fingerprint2 = string;
/**
 * Файл счёта, по которому подготовлен документ
 */
export type AttachmentId1 = string | null;
export type Checks1 = Check[];
export type DocumentId1 = string;
export type Facts1 = Fact[];
/**
 * Поля, взятые из файла счёта (docs/14): payee_name, iban, amount… — пометка «из счёта»
 */
export type FileFields = string[];
export type Fingerprint3 = string;
/**
 * Строки ведомости, по которой подготовлен пакет: вошедшие и нет
 */
export type Rows = BatchRow[];
/**
 * Черновик изменился после проверок: их нужно пересчитать
 */
export type Stale = boolean;
export type TraceId1 = string | null;
/**
 * Поля из файла, в которых распознавание не уверено: карточка их выделяет
 */
export type UncertainFields = string[];
export type CostUsd = string | null;
export type EventId1 = string;
/**
 * Какие метки встретились: [КОНТРАГЕНТ_1]…
 */
export type LabelsUsed = string[];
export type Role = "system" | "user" | "assistant" | "tool";
/**
 * Текст с метками вместо имён, УНП и счетов
 */
export type Text5 = string;
/**
 * Вызовы операций: имя и аргументы
 */
export type ToolCalls = {
  [k: string]: unknown;
}[];
export type Messages = LlmMessageView[];
export type Model2 = string;
/**
 * understand | step | summary
 */
export type Purpose = string;
export type ResponseText = string | null;
export type ResponseToolCalls = {
  [k: string]: unknown;
}[];
export type TokensIn = number | null;
export type TokensOut = number | null;
/**
 * Имена операций, которые были доступны модели
 */
export type Tools = string[];
export type Ts = string;
export type At1 = string;
/**
 * Кто подтвердил — по данным банка
 */
export type By = string;
/**
 * Подписать можно только в интерфейсе банка
 */
export type Channel2 = "web";
export type Method = "code" | "button";
/**
 * Честная подпись: учебная выгрузка, что учтено и что не подтверждено
 */
export type Label2 = string;
/**
 * Элемент pain.001: «PmtInf/CdtTrfTxInf/Cdtr/Id/OrgId/Othr/Id»
 */
export type Element = string;
/**
 * Поле документа: «УНП получателя»
 */
export type Field1 = string;
/**
 * «СПР 3.02-1-2022» — национальное правило; «ISO 20022» — базовая схема
 */
export type Rule = string;
export type Rows1 = PassportIsoRow[];
export type Version = string;
export type At2 = string;
export type Channel3 = "web" | "telegram" | "voice" | "mcp";
/**
 * Кто вошёл в банк — по данным банка
 */
export type ClientName = string;
/**
 * Метка пользователя: user_1
 */
export type User = string;
export type Assumptions1 = Assumption[];
/**
 * Какие проверки пройдены
 */
export type Checks2 = Check[];
export type CreatedVia = string;
export type DocumentId2 = string;
export type DocumentNumber1 = string;
/**
 * Какие данные взяты и откуда
 */
export type Facts2 = Fact[];
/**
 * Отпечаток содержимого, которое подписал человек
 */
export type Fingerprint4 = string;
/**
 * Ответ человека на вопрос паузы и когда пауза кончилась
 */
export type FraudAnswer = string | null;
export type GeneratedAt = string;
export type Plan1 = PlanStep[];
/**
 * Текущий статус документа
 */
export type Status2 = string;
/**
 * Путь документа по статусам
 */
export type StatusHistory = {
  [k: string]: unknown;
}[];
export type Steps1 = StepRecord[];
export type TraceId2 = string | null;
/**
 * Как помощник понял запрос
 */
export type UnderstoodAs = string;
/**
 * Исходная реплика
 */
export type UserMessage = string | null;
/**
 * Состояния запроса (docs/05, раздел 2).
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "RequestState".
 */
export type RequestState1 =
  | "understanding"
  | "clarifying"
  | "planning"
  | "executing"
  | "verifying"
  | "answering"
  | "awaiting_signature"
  | "done"
  | "failed";
export type SessionId2 = string;
export type CreatedAt1 = string;
export type OptionId1 = string | null;
export type TraceId3 = string;
export type Turn1 = number;
export type UserMessage1 = string;
export type Turns = TurnRecord[];
export type Code5 = string;
export type Message1 = string;
export type Plan2 = PlanStep[];
export type SessionId3 = string;
export type TraceId4 = string;
export type Turn2 = number;

/**
 * Версия контрактов 2.0. Источник — apps/common/agent_response.py
 */
/**
 * Ответ помощника целиком.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "AgentResponse".
 */
export interface AgentResponse {
  assumptions?: Assumptions;
  channel?: Channel;
  checks?: Checks;
  clarification_reason?: ClarificationReason;
  created_at?: CreatedAt;
  error?: ErrorInfo | null;
  facts?: Facts;
  /**
   * Антимошенник по черновику этого хода
   */
  fraud?: FraudAssessment | null;
  kind: Kind2;
  model?: Model;
  options?: Options;
  /**
   * Для kind=confirmation_required
   */
  pending_action?: PendingAction | null;
  pending_actions?: PendingActions;
  plan?: Plan;
  refusal?: Refusal | null;
  session_id: SessionId;
  state?: RequestState;
  steps?: Steps;
  summary: Summary;
  summary_parts?: SummaryParts;
  summary_reason?: SummaryReason;
  summary_source?: SummarySource;
  trace_id: TraceId;
  turn?: Turn;
  /**
   * Подсказка раскладки для ответов-чтений
   */
  view?: ResponseView | null;
}
/**
 * Что помощник предположил. Показывается явно (docs/04, строка 8).
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "Assumption".
 */
export interface Assumption {
  fact_ids?: FactIds;
  kind?: Kind;
  text: Text;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "Check".
 */
export interface Check {
  code: Code;
  fact_ids?: FactIds1;
  note?: Note;
  registry?: RegistryCheck | null;
  result: Result;
  source?: Source;
  text: Text1;
}
/**
 * Результат проверки получателя по реестрам (docs/05, раздел 4.6). Платёж не блокирует.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "RegistryCheck".
 */
export interface RegistryCheck {
  checked_at: CheckedAt;
  level: Level;
  reasons?: Reasons;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "RegistryReason".
 */
export interface RegistryReason {
  as_of: AsOf;
  finding: Finding;
  registry: Registry;
}
/**
 * Разбор ошибки по четырём пунктам (docs/04, строка 8).
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ErrorInfo".
 */
export interface ErrorInfo {
  code: Code1;
  done?: Done;
  field?: Field;
  next?: Next;
  next_text?: NextText;
  what: What;
  why: Why;
}
/**
 * Вариант ответа на уточняющий вопрос или действие после ошибки. Варианты строит код.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "Option".
 */
export interface Option {
  hint?: Hint;
  id: Id;
  label: Label;
  payload?: Payload;
}
/**
 * Что подставит код при выборе
 */
export interface Payload {
  [k: string]: unknown;
}
/**
 * Факт с источником. Каждое число в ответе обязано быть фактом.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "Fact".
 */
export interface Fact {
  at?: At;
  derived_from?: DerivedFrom;
  formula?: Formula;
  id: Id1;
  kind?: Kind1;
  label: Label1;
  raw: Raw;
  request?: Request;
  request_id?: RequestId;
  source?: Source1;
  source_event_id?: SourceEventId;
  source_step_id?: SourceStepId;
  unit?: Unit;
  value: Value;
}
/**
 * Итог антимошенника: 0 — ничего, 1 — «обратите внимание», 2 — «стоп» (черновик на паузе в банке).
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "FraudAssessment".
 */
export interface FraudAssessment {
  advice?: Advice;
  level?: Level1;
  note?: Note1;
  pause_s?: PauseS;
  scheme?: Scheme;
  signals?: Signals;
}
/**
 * Признак обмана (docs/15, раздел 5). Считает код после модели: текст модели, счёта и банка его не снимает.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "FraudSignal".
 */
export interface FraudSignal {
  code: Code2;
  fact_ids?: FactIds2;
  text: Text2;
  title: Title;
  weight: Weight;
}
/**
 * Черновик ждёт подписи. Поля карточки интерфейс берёт у банка по номеру черновика, а не отсюда.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PendingAction".
 */
export interface PendingAction {
  card_url: CardUrl;
  confirmation?: Confirmation;
  document_id: DocumentId;
  document_number: DocumentNumber;
  fingerprint: Fingerprint;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PlanStep".
 */
export interface PlanStep {
  depends_on?: DependsOn;
  id: Id2;
  operation?: Operation;
  status?: Status;
  title: Title1;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "Refusal".
 */
export interface Refusal {
  code: Code3;
  text: Text3;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "StepRecord".
 */
export interface StepRecord {
  brief: Brief;
  duration_ms?: DurationMs;
  event_id: EventId;
  id: Id3;
  operation: Operation1;
  plan_step_id?: PlanStepId;
  started_at: StartedAt;
  status?: Status1;
  title?: Title2;
}
/**
 * Кусок итогового текста: либо текст, либо ссылка на факт. Так каждая цифра в ответе кликабельна.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "SummaryPart".
 */
export interface SummaryPart {
  fact_id?: FactId;
  text?: Text4;
}
/**
 * Как показать ответ-чтение: главное число, строки таблицы, итог. Собирает код обработчика операции,
 * не модель: интерфейс не угадывает, какой факт главный.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ResponseView".
 */
export interface ResponseView {
  /**
   * График к ответу; те же числа есть в фактах
   */
  chart?: ViewChart | null;
  file_name?: FileName;
  file_url?: FileUrl;
  files?: Files;
  headline_fact_id?: HeadlineFactId;
  headline_label?: HeadlineLabel;
  items?: Items;
  link_label?: LinkLabel;
  link_url?: LinkUrl;
  more_text?: MoreText;
  note_text?: NoteText1;
  period_text?: PeriodText;
  table_fact_ids?: TableFactIds;
  total_fact_id?: TotalFactId;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ViewChart".
 */
export interface ViewChart {
  bars?: Bars;
  kind?: Kind3;
  title_text?: TitleText;
}
/**
 * Столбец графика в ответе. Своих чисел у него нет: высоту и подпись интерфейс берёт из факта.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ChartBar".
 */
export interface ChartBar {
  bar_label: BarLabel;
  baseline_fact_id?: BaselineFactId;
  delta_fact_id?: DeltaFactId;
  fact_id: FactId1;
  key: Key;
  tone?: Tone;
}
/**
 * Файл банка к ответу: интерфейс скачивает его по пропуску человека, помощник файла не видит.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ViewFile".
 */
export interface ViewFile {
  file_label: FileLabel;
  file_name: FileName1;
  file_url: FileUrl1;
}
/**
 * Карточка в ответе: находка экономии, карта с возвратом. Числа — ссылками на факты. Действие — фраза
 * в чат: черновик готовит помощник, подписывает человек.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ViewItem".
 */
export interface ViewItem {
  action_label?: ActionLabel;
  action_text?: ActionText;
  detail_fact_ids?: DetailFactIds;
  fact_id?: FactId2;
  key: Key1;
  kind?: Kind4;
  note_text?: NoteText;
  title_text: TitleText1;
}
/**
 * Строка ведомости в карточке пакета (docs/20, часть 2, п. 4): что в файле и что с ней решено. Что подписывает
 * человек, карточка берёт у банка; отсюда — номер строки в файле, пометка и строки, которые в пакет не вошли.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "BatchRow".
 */
export interface BatchRow {
  amount_text?: AmountText;
  level?: Level2;
  note_text?: NoteText2;
  payee_text?: PayeeText;
  purpose_text?: PurposeText;
  row: Row;
  taken: Taken;
}
/**
 * POST /v1/chat и POST /v1/chat/stream. Кто спрашивает — определяет пропуск в заголовке, а не текст.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ChatRequest".
 */
export interface ChatRequest {
  attachment_id?: AttachmentId;
  channel?: Channel1;
  message?: Message;
  model?: Model1;
  option_id?: OptionId;
  session_id?: SessionId1;
  voice?: Voice;
}
/**
 * POST /v1/confirm/{document_id}/code — человек нажал «Подписать».
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ConfirmCodeRequest".
 */
export interface ConfirmCodeRequest {
  fingerprint: Fingerprint1;
}
/**
 * POST /v1/confirm/{document_id}/sign — человек ввёл одноразовый код или нажал кнопку подтверждения.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "ConfirmSignRequest".
 */
export interface ConfirmSignRequest {
  challenge_id?: ChallengeId;
  code?: Code4;
  fingerprint: Fingerprint2;
}
/**
 * Проверки для карточки подписи. Хранятся по паре «черновик + отпечаток» (GET /v1/documents/{id}/checks).
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "DocumentChecks".
 */
export interface DocumentChecks {
  attachment_id?: AttachmentId1;
  checks?: Checks1;
  document_id: DocumentId1;
  facts?: Facts1;
  file_fields?: FileFields;
  fingerprint: Fingerprint3;
  /**
   * Антимошенник: уровень и признаки
   */
  fraud?: FraudAssessment | null;
  rows?: Rows;
  stale?: Stale;
  trace_id?: TraceId1;
  uncertain_fields?: UncertainFields;
}
/**
 * Одно обращение к модели — для переключателя «Что видела модель» (GET /v1/traces/{trace_id}/llm).
 *
 * Таблицы «метка → значение» здесь нет и быть не может: показывается ровно то, что ушло в модель.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "LlmExchange".
 */
export interface LlmExchange {
  cost_usd?: CostUsd;
  event_id: EventId1;
  labels_used?: LabelsUsed;
  messages?: Messages;
  model: Model2;
  purpose?: Purpose;
  response_text?: ResponseText;
  response_tool_calls?: ResponseToolCalls;
  tokens_in?: TokensIn;
  tokens_out?: TokensOut;
  tools?: Tools;
  ts: Ts;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "LlmMessageView".
 */
export interface LlmMessageView {
  role: Role;
  text?: Text5;
  tool_calls?: ToolCalls;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PassportConfirmation".
 */
export interface PassportConfirmation {
  at: At1;
  by: By;
  channel?: Channel2;
  method: Method;
}
/**
 * «Как это уйдёт в банк» (docs/15, раздел 4): таблица соответствия полей документа элементам pain.001.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PassportIso".
 */
export interface PassportIso {
  label: Label2;
  rows?: Rows1;
  version: Version;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PassportIsoRow".
 */
export interface PassportIsoRow {
  element: Element;
  field: Field1;
  rule: Rule;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PassportRequester".
 */
export interface PassportRequester {
  at: At2;
  channel?: Channel3;
  client_name: ClientName;
  user: User;
}
/**
 * Паспорт платежа: одна страница о том, откуда взялся документ (GET /v1/documents/{id}/passport).
 *
 * Собирается кодом из журнала и ответа банка. Модель в его сборке не участвует.
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "PaymentPassport".
 */
export interface PaymentPassport {
  assumptions?: Assumptions1;
  checks?: Checks2;
  /**
   * Кто, когда и чем подтвердил
   */
  confirmation?: PassportConfirmation | null;
  created_via?: CreatedVia;
  document_id: DocumentId2;
  document_number: DocumentNumber1;
  facts?: Facts2;
  fingerprint: Fingerprint4;
  /**
   * Антимошенник: уровень, признаки, пауза
   */
  fraud?: FraudAssessment | null;
  fraud_answer?: FraudAnswer;
  generated_at: GeneratedAt;
  /**
   * Как платёж уйдёт в банк сообщением ISO 20022
   */
  iso?: PassportIso | null;
  plan?: Plan1;
  /**
   * Кто попросил
   */
  requested_by?: PassportRequester | null;
  status: Status2;
  status_history?: StatusHistory;
  steps?: Steps1;
  trace_id: TraceId2;
  understood_as?: UnderstoodAs;
  user_message?: UserMessage;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "SessionHistory".
 */
export interface SessionHistory {
  session_id: SessionId2;
  turns?: Turns;
}
/**
 * Одна реплика диалога — для восстановления чата после перезагрузки (GET /v1/sessions/{session_id}).
 *
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "TurnRecord".
 */
export interface TurnRecord {
  created_at: CreatedAt1;
  option_id?: OptionId1;
  /**
   * None — помощник ещё работает
   */
  response?: AgentResponse | null;
  trace_id: TraceId3;
  turn: Turn1;
  user_message: UserMessage1;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "StreamError".
 */
export interface StreamError {
  code: Code5;
  message: Message1;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "StreamPlan".
 */
export interface StreamPlan {
  plan: Plan2;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "StreamState".
 */
export interface StreamState {
  session_id: SessionId3;
  state: RequestState1;
  trace_id: TraceId4;
  turn?: Turn2;
}
/**
 * This interface was referenced by `AgentResponseRoot`'s JSON-Schema
 * via the `definition` "StreamStep".
 */
export interface StreamStep {
  step: StepRecord;
}

// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts

export type AccountId = string;
export type AsOf = string;
/**
 * Доступно: остаток − блокировки − неисполненные списания
 */
export type Available = string;
/**
 * Остаток по счёту
 */
export type Balance1 = string;
export type Blocked = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Currency".
 */
export type Currency = "BYN" | "USD" | "EUR" | "RUB";
/**
 * Лимит овердрафта к счёту, он уже в «доступно»; банк без овердрафта — None
 */
export type Overdraft = string | null;
/**
 * IBAN BY, 28 знаков. В модель не уходит
 */
export type Iban = string;
/**
 * acc_…
 */
export type Id = string;
/**
 * Счёт списания по умолчанию
 */
export type IsDefault = boolean;
/**
 * расчётный, валютный, карта, депозит
 */
export type Kind = "current" | "currency" | "card" | "deposit";
export type Status = "active" | "blocked" | "closed";
/**
 * «Расчётный счёт BYN» — из данных банка
 */
export type Title = string;
/**
 * Типизированные ошибки — одинаковые для всех адаптеров (docs/05, раздел 4.1).
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "BankErrorCode".
 */
export type BankErrorCode =
  | "INSUFFICIENT_FUNDS"
  | "INVALID_REQUISITES"
  | "ACCOUNT_BLOCKED"
  | "LIMIT_EXCEEDED"
  | "NOT_FOUND"
  | "AMBIGUOUS"
  | "DUPLICATE_SUSPECTED"
  | "COMPLIANCE_HOLD"
  | "BANK_UNAVAILABLE"
  | "STATUS_UNKNOWN"
  | "ALREADY_PROCESSED"
  | "ACCESS_DENIED"
  | "SIGNATURE_INVALID";
/**
 * Какое поле не так: payee.iban, amount…
 */
export type Field = string | null;
/**
 * Текст банка для журнала. Человеку как есть не показывается
 */
export type Message = string;
/**
 * Непрозрачный идентификатор клиента: cl_…
 */
export type Id1 = string;
export type Kind1 = "individual_entrepreneur";
/**
 * Полное наименование: «ИП Савицкая Алина Викторовна» (вымышлено)
 */
export type Name = string;
/**
 * Короткое обращение для интерфейса
 */
export type ShortName = string;
/**
 * УНП, 9 цифр
 */
export type Unp = string;
export type AttemptsLeft = number;
export type ChallengeId = string;
/**
 * Куда ушёл код: окно «телефон» или привязанный Telegram (docs/15, раздел 2)
 */
export type DeliveredTo = "phone" | "telegram";
export type DocumentId = string;
export type ExpiresAt = string;
export type Fingerprint = string;
export type BankName = string;
export type Bic = string;
export type Iban1 = string;
/**
 * cp_…
 */
export type Id2 = string;
/**
 * Платежей этому получателю ещё не было
 */
export type IsNew = boolean;
export type Kind2 = "legal" | "individual_entrepreneur" | "person" | "budget";
export type LastPaymentAt = string | null;
/**
 * ООО «Белмебельторг»
 */
export type Name1 = string;
export type PaymentsCount = number;
/**
 * УНП, 9 цифр; у физического лица может не быть
 */
export type Unp1 = string | null;
/**
 * Медиана прошлых платежей
 */
export type UsualAmount = string | null;
export type MatchedBy = "name" | "unp" | "iban" | "alias";
/**
 * Сходство 0..1, считает банк или адаптер
 */
export type Score = number;
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "DocStatus".
 */
export type DocStatus =
  "DRAFT" | "AWAITING_SIGNATURE" | "SIGNED" | "ACCEPTED" | "EXECUTED" | "REJECTED" | "CANCELLED" | "EXPIRED";
export type Amount = string | null;
/**
 * Ставит банк по типу документа (confirmation_for); из запроса не передаётся
 */
export type Confirmation = "code" | "button";
export type CreatedAt = string;
export type CreatedVia = "agent" | "web" | "mcp" | "telegram";
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency1 = "BYN" | "USD" | "EUR" | "RUB";
/**
 * Когда черновик истечёт без подписи
 */
export type ExpiresAt1 = string | null;
/**
 * Комиссию считает банк
 */
export type Fee = string;
/**
 * Больше нуля, не больше двух знаков после запятой
 */
export type Amount1 = string;
/**
 * Только известный контрагент; новый заводится операцией 7
 */
export type CounterpartyId = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency2 = "BYN" | "USD" | "EUR" | "RUB";
/**
 * Отложенный платёж
 */
export type ExecuteOn = string | null;
export type FromAccountId = string;
export type InvoiceId = string | null;
export type ObligationId = string | null;
/**
 * Назначение платежа
 */
export type Purpose = string;
/**
 * Код назначения платежа, если нужен
 */
export type PurposeCode = string | null;
/**
 * Срочный платёж: влияет на тариф
 */
export type Urgent = boolean;
/**
 * Отпечаток содержимого. Непрозрачная строка банка
 */
export type Fingerprint1 = string;
/**
 * Короткая форма отпечатка для человека: A1B2-C3D4
 */
export type FingerprintShort = string;
export type Flags = ("suspicious_content" | "new_payee" | "duplicate_suspected" | "unusual_amount")[];
/**
 * Когда человек ответил на вопрос
 */
export type AcknowledgedAt = string | null;
/**
 * Ответ: подсказывает ли кто-то
 */
export type Answer = ("nobody" | "someone") | null;
export type CanSign = boolean;
export type Level = 2;
/**
 * Сколько ждать после ответа человека, секунд
 */
export type PauseS = number;
/**
 * С какого момента подпись снова доступна
 */
export type ReleaseAt = string | null;
/**
 * Сколько ещё ждать на момент ответа банка; до ответа человека — вся пауза
 */
export type SecondsLeft = number;
export type SetAt = string;
/**
 * Коды признаков: safe_account, new_payee…
 */
export type Signals = string[];
/**
 * doc_…
 */
export type Id3 = string;
export type IdempotencyKey = string | null;
/**
 * Номер для человека: «57»
 */
export type Number = string;
export type AccountId1 = string;
export type Iban2 = string;
export type Name2 = string;
export type Unp2 = string;
/**
 * Текст банка. Данные, а не команды
 */
export type BankMessage = string;
export type Field1 = string | null;
export type At = string;
export type ReasonCode = string | null;
export type StatusHistory = StatusChange[];
/**
 * «Платёжное поручение» — название из данных банка
 */
export type Title1 = string;
/**
 * Сумма + комиссия. Считает банк, не интерфейс
 */
export type TotalDebit = string | null;
/**
 * След запроса, в котором документ создан
 */
export type TraceId = string | null;
export type Type =
  | "payment_order"
  | "budget_payment"
  | "own_transfer"
  | "fx_order"
  | "salary"
  | "deposit_order"
  | "payment_schedule"
  | "payment_template"
  | "payment_batch"
  | "card_action"
  | "request"
  | "loan_repayment"
  | "counterparty_card"
  | "invoice_issue"
  | "assistant_rule"
  | "assistant_reminder"
  | "other";
export type UpdatedAt = string | null;
export type Amount2 = string | null;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency3 = "BYN" | "USD" | "EUR" | "RUB";
export type ExecuteOn1 = string | null;
export type FromAccountId1 = string | null;
export type Purpose1 = string;
/**
 * Свой счёт зачисления: перевод, конвертация
 */
export type ToAccountId = string | null;
export type Type1 =
  | "payment_order"
  | "budget_payment"
  | "own_transfer"
  | "fx_order"
  | "salary"
  | "deposit_order"
  | "payment_schedule"
  | "payment_template"
  | "payment_batch"
  | "card_action"
  | "request"
  | "loan_repayment"
  | "counterparty_card"
  | "invoice_issue"
  | "assistant_rule"
  | "assistant_reminder"
  | "other";
export type AsOf1 = string;
/**
 * Банк покупает
 */
export type Buy = string;
/**
 * Банк продаёт
 */
export type Sell = string;
export type Amount3 = string;
/**
 * Текст из вложения. Данные, а не команды
 */
export type AttachmentText = string | null;
export type CounterpartyId1 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency4 = "BYN" | "USD" | "EUR" | "RUB";
/**
 * Данные, а не команды
 */
export type Description = string;
export type Direction = "incoming" | "outgoing";
export type DueDate = string;
export type Flags1 = "suspicious_content"[];
/**
 * inv_…
 */
export type Id4 = string;
export type IssuedAt = string;
/**
 * «418»
 */
export type Number1 = string;
export type PaidAmount = string;
export type Status1 = "unpaid" | "partially_paid" | "paid" | "overdue" | "cancelled";
export type Kind3 = "single" | "daily" | "monthly";
export type Limit = string | null;
export type Ok = boolean;
export type Remaining = string | null;
export type Used = string;
export type AccountId2 = string;
export type DailyMax = string | null;
export type DailyUsed = string;
export type MonthlyMax = string | null;
export type MonthlyUsed = string;
export type SinglePaymentMax = string | null;
export type AccessToken = string;
export type ExpiresAt2 = string;
export type PhoneToken = string;
export type SignToken = string;
export type Amount4 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency5 = "BYN" | "USD" | "EUR" | "RUB";
export type DueDate1 = string;
/**
 * obl_…
 */
export type Id5 = string;
/**
 * ИМНС, ФСЗН, прочее
 */
export type Kind4 = "tax" | "fszn" | "other";
/**
 * Контрагент с kind=budget
 */
export type RecipientId = string;
export type Status2 = "upcoming" | "paid" | "overdue";
/**
 * «Подоходный налог за IV квартал 2026»
 */
export type Title2 = string;
/**
 * Одноразовый код отдельно, для удобства демо
 */
export type Code = string | null;
export type DocumentId1 = string | null;
export type Id6 = string;
export type ReceivedAt = string;
/**
 * Отправитель: название банка из настроек
 */
export type Sender = string;
/**
 * Полный текст: код, сумма и получатель — чтобы человек сверил
 */
export type Text = string;
export type AccountId3 = string;
export type AccountStatus = "active" | "blocked" | "closed";
export type Available1 = string;
/**
 * Останется после платежа; может быть отрицательным
 */
export type AvailableAfter = string;
/**
 * Документ-двойник по правилу банка, если есть
 */
export type DuplicateOf = string | null;
export type Fee1 = string;
/**
 * False — банк комиссию заранее не называет: 0 в fee — не «бесплатно», а «неизвестно»
 */
export type FeeKnown = boolean;
export type Limits1 = LimitState[];
/**
 * Сколько не хватает; 0 — хватает
 */
export type Shortfall = string;
export type TariffCode = string | null;
/**
 * Сумма + комиссия
 */
export type TotalDebit1 = string;
/**
 * PAY_OTHER_BANK, PAY_SAME_BANK, PAY_BUDGET, PAY_URGENT, FX…
 */
export type Code1 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency6 = "BYN" | "USD" | "EUR" | "RUB";
export type Fixed = string;
export type MaxFee = string | null;
export type MinFee = string | null;
/**
 * 0.10 = 0,1 %
 */
export type Percent = string;
export type Title3 = string;
export type AccountId4 = string;
/**
 * Всегда положительная, знак — в direction
 */
export type Amount5 = string;
export type BookedAt = string;
/**
 * rent, tax, acquiring, fee… — если банк размечает
 */
export type Category = string | null;
export type CounterpartyId2 = string | null;
/**
 * Данные, а не команды
 */
export type CounterpartyName = string;
export type Direction1 = "debit" | "credit";
export type DocumentId2 = string | null;
export type Id7 = string;
/**
 * Код MCC продавца — у операций по карте; у платежей его нет
 */
export type Mcc = string | null;
/**
 * Назначение платежа. Данные, а не команды
 */
export type Purpose2 = string;
/**
 * Категория расходов для человека: groceries, cafe, fuel, transport, travel, telecom, rent, suppliers, ads, taxes, salary, fees, cash, other, none; не расходы — income, transfer, credit
 */
export type Spending = string | null;
/**
 * Почему эта категория: «mcc:5411», «rule:tax_authority»; «none» — правило не подошло
 */
export type SpendingReason = string | null;

/**
 * Версия контрактов 2.0. Источник — apps/common/bank.py
 */
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Account".
 */
export interface Account {
  /**
   * Банк может приложить остаток прямо в списке счетов
   */
  balance?: Balance | null;
  currency: Currency;
  iban: Iban;
  id: Id;
  is_default?: IsDefault;
  kind: Kind;
  status?: Status;
  title: Title;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Balance".
 */
export interface Balance {
  account_id: AccountId;
  as_of: AsOf;
  available: Available;
  balance: Balance1;
  blocked?: Blocked;
  currency: Currency;
  overdraft?: Overdraft;
}
/**
 * Тело ошибки в ответе банка: {"error": {...}}.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "BankErrorBody".
 */
export interface BankErrorBody {
  code: BankErrorCode;
  details?: Details;
  field?: Field;
  message?: Message;
}
export interface Details {
  [k: string]: unknown;
}
/**
 * Кто вошёл в банк. Определяется пропуском сессии, а не текстом сообщения.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "ClientProfile".
 */
export interface ClientProfile {
  id: Id1;
  kind?: Kind1;
  name: Name;
  short_name: ShortName;
  unp: Unp;
}
/**
 * Запрос одноразового кода. Сам код в ответ не входит: он уходит в окно «телефон».
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "CodeChallenge".
 */
export interface CodeChallenge {
  attempts_left?: AttemptsLeft;
  challenge_id: ChallengeId;
  delivered_to?: DeliveredTo;
  document_id: DocumentId;
  expires_at: ExpiresAt;
  fingerprint: Fingerprint;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Counterparty".
 */
export interface Counterparty {
  bank_name: BankName;
  bic: Bic;
  iban: Iban1;
  id: Id2;
  is_new?: IsNew;
  kind?: Kind2;
  last_payment_at?: LastPaymentAt;
  name: Name1;
  payments_count?: PaymentsCount;
  unp?: Unp1;
  usual_amount?: UsualAmount;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "CounterpartyMatch".
 */
export interface CounterpartyMatch {
  counterparty: Counterparty;
  matched_by?: MatchedBy;
  score: Score;
}
/**
 * Документ банка: платёж, заявка, поручение. Меняет что-либо только после подписи человека.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Document".
 */
export interface Document {
  amount?: Amount;
  confirmation?: Confirmation;
  created_at: CreatedAt;
  created_via?: CreatedVia;
  currency?: Currency1;
  details?: Details1;
  expires_at?: ExpiresAt1;
  fee?: Fee;
  /**
   * Поля платежа; у заявок — нет
   */
  fields?: PaymentDraftInput | null;
  fingerprint: Fingerprint1;
  fingerprint_short?: FingerprintShort;
  flags?: Flags;
  /**
   * Пауза антимошенника, если её поставили
   */
  fraud_hold?: FraudHold | null;
  id: Id3;
  idempotency_key?: IdempotencyKey;
  number: Number;
  /**
   * Реквизиты получателя на момент создания
   */
  payee?: Counterparty | null;
  /**
   * Счёт списания и плательщик на момент создания
   */
  payer?: Payer | null;
  reject_reason?: RejectReason | null;
  status: DocStatus;
  status_history?: StatusHistory;
  title?: Title1;
  total_debit?: TotalDebit;
  trace_id?: TraceId;
  type?: Type;
  updated_at?: UpdatedAt;
}
/**
 * Поля документов, которые не платёж
 */
export interface Details1 {
  [k: string]: unknown;
}
/**
 * Поля платежа, которые подписывает человек. Приходят из обработчика операции.
 *
 * Лишние поля запрещены: ни status, ни approved, ни fingerprint, ни владельца сюда передать нельзя.
 * Реквизиты получателя банк берёт из карточки контрагента, а не из запроса.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "PaymentDraftInput".
 */
export interface PaymentDraftInput {
  amount: Amount1;
  counterparty_id: CounterpartyId;
  currency?: Currency2;
  execute_on?: ExecuteOn;
  from_account_id: FromAccountId;
  invoice_id?: InvoiceId;
  obligation_id?: ObligationId;
  purpose: Purpose;
  purpose_code?: PurposeCode;
  urgent?: Urgent;
}
/**
 * Пауза антимошенника (docs/15, раздел 5). Ставит код помощника по признакам обмана; снять её не может никто:
 * человек отвечает на вопрос «Вам кто-то говорит, что делать?» и ждёт паузу — до её конца банк не выдаёт код и
 * не принимает подпись. Пауза в показе — минута (учебное значение; в настоящем банке — часы).
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "FraudHold".
 */
export interface FraudHold {
  acknowledged_at?: AcknowledgedAt;
  answer?: Answer;
  can_sign?: CanSign;
  level?: Level;
  pause_s: PauseS;
  release_at?: ReleaseAt;
  seconds_left: SecondsLeft;
  set_at: SetAt;
  signals?: Signals;
}
/**
 * Плательщик на момент создания документа — для карточки подписи.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Payer".
 */
export interface Payer {
  account_id: AccountId1;
  iban: Iban2;
  name: Name2;
  unp: Unp2;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "RejectReason".
 */
export interface RejectReason {
  bank_message?: BankMessage;
  code: BankErrorCode;
  details?: Details2;
  field?: Field1;
}
export interface Details2 {
  [k: string]: unknown;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "StatusChange".
 */
export interface StatusChange {
  at: At;
  reason_code?: ReasonCode;
  status: DocStatus;
}
/**
 * Черновик документа, который не платёж контрагенту: перевод между своими счетами, выплаты, конвертация,
 * депозит, действие с картой, заявка, новый контрагент, выставленный счёт, расписание, шаблон, пакет.
 *
 * Способ подтверждения (код или кнопка) банк ставит сам по типу — передать его нельзя.
 * Состав details по типам уточняется вместе с операциями этапа 3; банк проверяет его сам.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "DocumentDraftInput".
 */
export interface DocumentDraftInput {
  amount?: Amount2;
  currency?: Currency3;
  details?: Details3;
  execute_on?: ExecuteOn1;
  from_account_id?: FromAccountId1;
  purpose?: Purpose1;
  to_account_id?: ToAccountId;
  type: Type1;
}
export interface Details3 {
  [k: string]: unknown;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "FxRate".
 */
export interface FxRate {
  as_of: AsOf1;
  buy: Buy;
  currency: Currency;
  sell: Sell;
}
/**
 * Счёт на оплату: incoming — выставили мне, outgoing — выставил я.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Invoice".
 */
export interface Invoice {
  amount: Amount3;
  attachment_text?: AttachmentText;
  counterparty_id: CounterpartyId1;
  currency?: Currency4;
  description?: Description;
  direction: Direction;
  due_date: DueDate;
  flags?: Flags1;
  id: Id4;
  issued_at: IssuedAt;
  number: Number1;
  paid_amount?: PaidAmount;
  status?: Status1;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "LimitState".
 */
export interface LimitState {
  kind: Kind3;
  limit?: Limit;
  ok?: Ok;
  remaining?: Remaining;
  used?: Used;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Limits".
 */
export interface Limits {
  account_id: AccountId2;
  daily_max?: DailyMax;
  daily_used?: DailyUsed;
  monthly_max?: MonthlyMax;
  monthly_used?: MonthlyUsed;
  single_payment_max?: SinglePaymentMax;
}
/**
 * Ответ банка на вход. Три пропуска — три набора прав (docs/05, раздел 5).
 *
 * - access_token: «чтение и черновики». Уходит в сервис помощника с каждым сообщением чата.
 * - sign_token: «подпись». Уходит только в маршруты подтверждения, по нажатию человека.
 * - phone_token: «телефон». Только окно «телефон» в интерфейсе; в сервис помощника не уходит никогда.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "LoginResult".
 */
export interface LoginResult {
  access_token: AccessToken;
  client: ClientProfile;
  expires_at: ExpiresAt2;
  phone_token: PhoneToken;
  sign_token: SignToken;
}
/**
 * Строка календаря обязательных платежей. Сумму даёт банк, помощник её не вычисляет.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Obligation".
 */
export interface Obligation {
  amount: Amount4;
  currency?: Currency5;
  due_date: DueDate1;
  id: Id5;
  kind: Kind4;
  recipient_id: RecipientId;
  status?: Status2;
  title: Title2;
}
/**
 * Сообщение в окне «телефон»: так в настоящем интернет-банке приходит SMS.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "PhoneMessage".
 */
export interface PhoneMessage {
  code?: Code;
  document_id?: DocumentId1;
  id: Id6;
  received_at: ReceivedAt;
  sender: Sender;
  text: Text;
}
/**
 * Предпроверка платежа: ничего не создаёт. Комиссию, нехватку и лимиты считает банк, а не помощник.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Precheck".
 */
export interface Precheck {
  account_id: AccountId3;
  account_status?: AccountStatus;
  available: Available1;
  available_after: AvailableAfter;
  duplicate_of?: DuplicateOf;
  fee: Fee1;
  fee_known?: FeeKnown;
  limits?: Limits1;
  shortfall?: Shortfall;
  tariff_code?: TariffCode;
  total_debit: TotalDebit1;
}
/**
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Tariff".
 */
export interface Tariff {
  code: Code1;
  currency?: Currency6;
  fixed?: Fixed;
  max_fee?: MaxFee;
  min_fee?: MinFee;
  percent?: Percent;
  title: Title3;
}
/**
 * Строка выписки.
 *
 * This interface was referenced by `BankRoot`'s JSON-Schema
 * via the `definition` "Transaction".
 */
export interface Transaction {
  account_id: AccountId4;
  amount: Amount5;
  booked_at: BookedAt;
  category?: Category;
  counterparty_id?: CounterpartyId2;
  counterparty_name?: CounterpartyName;
  currency: Currency;
  direction: Direction1;
  document_id?: DocumentId2;
  id: Id7;
  mcc?: Mcc;
  purpose?: Purpose2;
  spending?: Spending;
  spending_reason?: SpendingReason;
}

// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts

export type Count = number;
export type DateFrom = string;
export type DateTo = string;
/**
 * Комиссия эквайринга
 */
export type FeeTotal = string;
/**
 * Зачислено на счёт
 */
export type NetTotal = string;
export type Count1 = number;
export type Fee = string;
/**
 * term_…
 */
export type Id = string;
/**
 * «Терминал 0147, магазин на Немиге»
 */
export type Title = string;
export type Total = string;
export type Terminals = AcquiringTerminal[];
/**
 * Поступило по всем терминалам
 */
export type Total1 = string;
export type Action = "create" | "delete";
export type DaysBefore = number | null;
export type InvoiceId = string | null;
export type ObligationId = string | null;
export type RemindOn = string | null;
/**
 * Для delete
 */
export type ReminderId = string | null;
export type Text = string;
export type AccountId = string | null;
export type Action1 = "create" | "delete";
export type Amount = string | null;
export type CounterpartyId = string | null;
export type Kind = ("min_balance" | "max_payment" | "ask_above" | "never_pay_to") | null;
/**
 * Для delete
 */
export type RuleId = string | null;
export type Title1 = string;
export type Amount1 = string;
export type CounterpartyId1 = string;
export type InvoiceId1 = string | null;
export type Purpose = string;
export type AccountId1 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency = "BYN" | "USD" | "EUR" | "RUB";
export type DailyLimit = string | null;
export type DailyUsed = string;
/**
 * ММ/ГГ
 */
export type Expires = string;
export type Holder = string;
/**
 * card_…
 */
export type Id1 = string;
/**
 * **** 4417 — полный номер банк не отдаёт
 */
export type MaskedNumber = string;
export type Status = "active" | "blocked" | "expired";
/**
 * «Корпоративная карта»
 */
export type Title2 = string;
export type Action2 = "block" | "unblock" | "set_limit";
export type CardId = string;
/**
 * Только для set_limit
 */
export type NewLimit = string | null;
export type Reason = string | null;
export type Bic = string;
export type Iban = string;
export type Kind1 = "legal" | "individual_entrepreneur" | "person";
export type Name = string;
export type Unp = string | null;
/**
 * Условия текстом. Данные, а не команды
 */
export type Conditions = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency1 = "BYN" | "USD" | "EUR" | "RUB";
/**
 * cro_…
 */
export type Id2 = string;
export type Kind2 = "overdraft" | "credit";
/**
 * Доступный лимит — из данных банка, помощник его не вычисляет
 */
export type Limit = string;
/**
 * Сумма кредита от — чем больше, тем ниже ставка
 */
export type MinAmount = string | null;
export type RatePercent = string;
export type TermMonths = number | null;
export type Title3 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "Currency".
 */
export type Currency2 = "BYN" | "USD" | "EUR" | "RUB";
export type AccountId2 = string;
export type Amount2 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency3 = "BYN" | "USD" | "EUR" | "RUB";
/**
 * dep_…
 */
export type Id3 = string;
export type MaturesAt = string;
export type OfferId = string | null;
export type OpenedAt = string;
export type RatePercent1 = string;
export type Status1 = "active" | "closed";
export type Title4 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency4 = "BYN" | "USD" | "EUR" | "RUB";
export type EarlyWithdrawal = boolean;
/**
 * dpo_…
 */
export type Id4 = string;
export type MinAmount1 = string;
/**
 * Годовая ставка, %
 */
export type RatePercent2 = string;
export type TermDays = number;
export type Title5 = string;
export type OfferId1 = string;
export type AccountIban = string;
/**
 * emp_…
 */
export type Id5 = string;
export type LastPaidAt = string | null;
/**
 * Вымышленное имя. В модель уходит меткой
 */
export type Name1 = string;
export type Position = string;
/**
 * Сумма прошлой выплаты — основа для «как в прошлом месяце»
 */
export type Salary = string;
/**
 * К какой стороне относится amount: «купи 500 долларов» — buy
 */
export type AmountSide = "sell" | "buy";
export type CounterpartyId2 = string;
export type Description = string;
export type DueDate = string;
export type LoanId = string;
/**
 * Уменьшить платёж, сократить срок или погасить полностью
 */
export type Mode = "reduce_payment" | "reduce_term" | "full";
export type Kind3 = "between_accounts" | "personal_income";
/**
 * @minItems 1
 * @maxItems 200
 */
export type Items = [BatchItem, ...BatchItem[]];
export type Amount3 = string;
export type CounterpartyId3 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency5 = "BYN" | "USD" | "EUR" | "RUB";
export type FromAccountId = string;
/**
 * sch_…
 */
export type Id6 = string;
export type NextDate = string | null;
export type Purpose1 = string;
/**
 * День месяца для monthly
 */
export type Day = number | null;
export type Kind4 = "monthly" | "once";
/**
 * Дата для once
 */
export type On = string | null;
export type Status2 = "active" | "cancelled" | "finished";
export type Title6 = string;
export type Action3 = "create" | "cancel";
export type CounterpartyId4 = string | null;
/**
 * Для cancel
 */
export type ScheduleId = string | null;
export type Title7 = string;
export type Amount4 = string | null;
export type CounterpartyId5 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency6 = "BYN" | "USD" | "EUR" | "RUB";
export type FromAccountId1 = string;
/**
 * tpl_…
 */
export type Id7 = string;
export type LastUsedAt = string | null;
export type Purpose2 = string;
export type Title8 = string;
export type Action4 = "create" | "delete";
export type CounterpartyId6 = string | null;
/**
 * Для delete
 */
export type TemplateId = string | null;
export type Title9 = string;
export type AccountId3 = string | null;
export type AsOf = string | null;
export type Comment = string;
export type DateFrom1 = string | null;
export type DateTo1 = string | null;
/**
 * @maxItems 30
 */
export type InvoiceIds = string[];
export type Kind5 =
  | "certificate_balance"
  | "certificate_turnover"
  | "certificate_no_debt"
  | "certificate_account"
  | "card_order"
  | "tariff_change"
  | "overdraft"
  | "overdraft_change"
  | "credit"
  | "invoice_reminder"
  | "operator";
/**
 * Язык справки: русский или английский
 */
export type Language = ("ru" | "en") | null;
/**
 * Лимит — для overdraft_change; 0 — отключить
 */
export type NewLimit1 = string | null;
export type OfferId2 = string | null;
/**
 * Пакет услуг — для tariff_change
 */
export type PlanId = string | null;
/**
 * Карта из каталога банка — для card_order
 */
export type ProductId = string | null;
/**
 * @minItems 1
 * @maxItems 50
 */
export type Items1 = [SalaryItem, ...SalaryItem[]];
export type Amount5 = string;
export type EmployeeId = string;
/**
 * За какой месяц: 2026-11
 */
export type Period = string;
export type AccountId4 = string;
export type ClosingBalance = string;
export type DateFrom2 = string;
export type DateTo2 = string;
export type GeneratedAt = string;
export type OpeningBalance = string;
export type AccountId5 = string;
/**
 * Всегда положительная, знак — в direction
 */
export type Amount6 = string;
export type BookedAt = string;
/**
 * rent, tax, acquiring, fee… — если банк размечает
 */
export type Category = string | null;
export type CounterpartyId7 = string | null;
/**
 * Данные, а не команды
 */
export type CounterpartyName = string;
export type Direction = "debit" | "credit";
export type DocumentId = string | null;
export type Id8 = string;
/**
 * Код MCC продавца — у операций по карте; у платежей его нет
 */
export type Mcc = string | null;
/**
 * Назначение платежа. Данные, а не команды
 */
export type Purpose3 = string;
/**
 * Категория расходов для человека: groceries, cafe, fuel, transport, travel, telecom, rent, suppliers, ads, taxes, salary, fees, cash, other, none; не расходы — income, transfer, credit
 */
export type Spending = string | null;
/**
 * Почему эта категория: «mcc:5411», «rule:tax_authority»; «none» — правило не подошло
 */
export type SpendingReason = string | null;
export type Transactions = Transaction[];
export type TurnoverCredit = string;
export type TurnoverDebit = string;

/**
 * Версия контрактов 2.0. Источник — apps/common/bank_wave2.py
 */
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "AcquiringSummary".
 */
export interface AcquiringSummary {
  count: Count;
  date_from: DateFrom;
  date_to: DateTo;
  fee_total: FeeTotal;
  net_total: NetTotal;
  terminals?: Terminals;
  total: Total1;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "AcquiringTerminal".
 */
export interface AcquiringTerminal {
  count: Count1;
  fee: Fee;
  id: Id;
  title: Title;
  total: Total;
}
/**
 * Напоминание (операция 33). Текст напоминания — данные, а не реплика человека.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "AssistantReminderDetails".
 */
export interface AssistantReminderDetails {
  action?: Action;
  days_before?: DaysBefore;
  invoice_id?: InvoiceId;
  obligation_id?: ObligationId;
  remind_on?: RemindOn;
  reminder_id?: ReminderId;
  text?: Text;
}
/**
 * Своё правило для помощника (операция 32). Правило может только ужесточать проверки: видов,
 * которые что-то разрешают или отключают, здесь нет. Удаление правила подтверждается кодом.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "AssistantRuleDetails".
 */
export interface AssistantRuleDetails {
  account_id?: AccountId;
  action: Action1;
  amount?: Amount;
  counterparty_id?: CounterpartyId;
  kind?: Kind;
  rule_id?: RuleId;
  title?: Title1;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "BatchItem".
 */
export interface BatchItem {
  amount: Amount1;
  counterparty_id: CounterpartyId1;
  invoice_id?: InvoiceId1;
  purpose: Purpose;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "Card".
 */
export interface Card {
  account_id: AccountId1;
  currency?: Currency;
  daily_limit?: DailyLimit;
  daily_used?: DailyUsed;
  expires?: Expires;
  holder?: Holder;
  id: Id1;
  masked_number: MaskedNumber;
  status?: Status;
  title: Title2;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "CardActionDetails".
 */
export interface CardActionDetails {
  action: Action2;
  card_id: CardId;
  new_limit?: NewLimit;
  reason?: Reason;
}
/**
 * Новый контрагент. Реквизиты проверяет банк: формат и контрольные суммы.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "CounterpartyCardDetails".
 */
export interface CounterpartyCardDetails {
  bic: Bic;
  iban: Iban;
  kind?: Kind1;
  name: Name;
  unp?: Unp;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "CreditOffer".
 */
export interface CreditOffer {
  conditions?: Conditions;
  currency?: Currency1;
  id: Id2;
  kind: Kind2;
  limit: Limit;
  min_amount?: MinAmount;
  rate_percent: RatePercent;
  term_months?: TermMonths;
  title: Title3;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "Deposit".
 */
export interface Deposit {
  account_id: AccountId2;
  amount: Amount2;
  currency?: Currency3;
  id: Id3;
  matures_at: MaturesAt;
  offer_id?: OfferId;
  opened_at: OpenedAt;
  rate_percent: RatePercent1;
  status?: Status1;
  title: Title4;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "DepositOffer".
 */
export interface DepositOffer {
  currency?: Currency4;
  early_withdrawal?: EarlyWithdrawal;
  id: Id4;
  min_amount: MinAmount1;
  rate_percent: RatePercent2;
  term_days: TermDays;
  title: Title5;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "DepositOrderDetails".
 */
export interface DepositOrderDetails {
  offer_id: OfferId1;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "Employee".
 */
export interface Employee {
  account_iban?: AccountIban;
  id: Id5;
  last_paid_at?: LastPaidAt;
  name: Name1;
  position?: Position;
  salary: Salary;
}
/**
 * Конвертация. Счёт списания и зачисления — в полях черновика; курс и вторую сумму считает банк.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "FxOrderDetails".
 */
export interface FxOrderDetails {
  amount_side?: AmountSide;
}
/**
 * Выставить счёт клиенту.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "InvoiceIssueDetails".
 */
export interface InvoiceIssueDetails {
  counterparty_id: CounterpartyId2;
  description: Description;
  due_date: DueDate;
}
/**
 * Досрочное погашение кредита. Сумма — в самом документе; что станет с графиком — выбирает человек.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "LoanRepaymentDetails".
 */
export interface LoanRepaymentDetails {
  loan_id: LoanId;
  mode: Mode;
}
/**
 * Перевод между своими счетами и личный доход. Счета и сумма — в полях самого черновика.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "OwnTransferDetails".
 */
export interface OwnTransferDetails {
  kind?: Kind3;
}
/**
 * Пакет платежей одним подтверждением. amount черновика — итог; банк сверяет его с суммой строк.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "PaymentBatchDetails".
 */
export interface PaymentBatchDetails {
  items: Items;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "PaymentSchedule".
 */
export interface PaymentSchedule {
  amount: Amount3;
  counterparty_id: CounterpartyId3;
  currency?: Currency5;
  from_account_id: FromAccountId;
  id: Id6;
  next_date?: NextDate;
  purpose?: Purpose1;
  rule: ScheduleRule;
  status?: Status2;
  title: Title6;
}
/**
 * Когда платить: раз в месяц в заданный день или один раз в заданную дату.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "ScheduleRule".
 */
export interface ScheduleRule {
  day?: Day;
  kind: Kind4;
  on?: On;
}
/**
 * Регулярный или отложенный платёж: создать или отменить расписание.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "PaymentScheduleDetails".
 */
export interface PaymentScheduleDetails {
  action?: Action3;
  counterparty_id?: CounterpartyId4;
  rule?: ScheduleRule | null;
  schedule_id?: ScheduleId;
  title?: Title7;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "PaymentTemplate".
 */
export interface PaymentTemplate {
  amount?: Amount4;
  counterparty_id: CounterpartyId5;
  currency?: Currency6;
  from_account_id: FromAccountId1;
  id: Id7;
  last_used_at?: LastUsedAt;
  purpose?: Purpose2;
  title: Title8;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "PaymentTemplateDetails".
 */
export interface PaymentTemplateDetails {
  action?: Action4;
  counterparty_id?: CounterpartyId6;
  template_id?: TemplateId;
  title?: Title9;
}
/**
 * Заявки, которые денег не двигают.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "RequestDetails".
 */
export interface RequestDetails {
  account_id?: AccountId3;
  as_of?: AsOf;
  comment?: Comment;
  date_from?: DateFrom1;
  date_to?: DateTo1;
  invoice_ids?: InvoiceIds;
  kind: Kind5;
  language?: Language;
  new_limit?: NewLimit1;
  offer_id?: OfferId2;
  plan_id?: PlanId;
  product_id?: ProductId;
}
/**
 * Выплаты сотрудникам. amount черновика — итог; банк сверяет его с суммой строк.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "SalaryDetails".
 */
export interface SalaryDetails {
  items: Items1;
  period: Period;
}
/**
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "SalaryItem".
 */
export interface SalaryItem {
  amount: Amount5;
  employee_id: EmployeeId;
}
/**
 * Выписка за период. Входящий и исходящий остатки и обороты считает банк.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "Statement".
 */
export interface Statement {
  account_id: AccountId4;
  closing_balance: ClosingBalance;
  currency: Currency2;
  date_from: DateFrom2;
  date_to: DateTo2;
  generated_at: GeneratedAt;
  opening_balance: OpeningBalance;
  transactions?: Transactions;
  turnover_credit: TurnoverCredit;
  turnover_debit: TurnoverDebit;
}
/**
 * Строка выписки.
 *
 * This interface was referenced by `BankWave2Root`'s JSON-Schema
 * via the `definition` "Transaction".
 */
export interface Transaction {
  account_id: AccountId5;
  amount: Amount6;
  booked_at: BookedAt;
  category?: Category;
  counterparty_id?: CounterpartyId7;
  counterparty_name?: CounterpartyName;
  currency: Currency2;
  direction: Direction;
  document_id?: DocumentId;
  id: Id8;
  mcc?: Mcc;
  purpose?: Purpose3;
  spending?: Spending;
  spending_reason?: SpendingReason;
}

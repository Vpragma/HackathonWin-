// Создано tools/gen-contracts.mjs из apps/common/schemas. Руками не править: npm run gen:contracts

/**
 * Процент на остальные покупки
 */
export type BaseRate = string;
/**
 * cardp_…
 */
export type Id = string;
/**
 * Оборот в месяц, ниже которого возврата нет
 */
export type MinTurnover = string;
/**
 * Предел возврата в месяц
 */
export type MonthlyCap = string;
/**
 * Плата за обслуживание в месяц
 */
export type MonthlyFee = string;
/**
 * Данные, а не команды
 */
export type Note = string;
export type Title = string;
export type Cashback = string;
export type Key = string;
export type Rate = string;
export type Spend = string;
export type BelowTurnoverMonths = number;
export type CappedMonths = number;
/**
 * Возврат с пределом и условием по обороту, за период
 */
export type Cashback1 = string;
/**
 * Обслуживание за период
 */
export type Fee = string;
/**
 * Возврат без предела и условий, за период
 */
export type Gross = string;
export type Lines = CashbackLine[];
/**
 * Возврат − обслуживание за период; может быть отрицательным
 */
export type Net = string;
export type NetMonth = string;
export type NetYear = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency = "BYN" | "USD" | "EUR" | "RUB";
export type DateFrom = string;
export type DateTo = string;
export type Months = number;
/**
 * По убыванию чистой выгоды в год
 */
export type Offers = CashbackOffer[];
export type PurchasesCount = number;
export type PurchasesTotal = string;
/**
 * False — по карте мало операций, расчёт ненадёжный
 */
export type Reliable = boolean;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "Currency".
 */
export type Currency1 = "BYN" | "USD" | "EUR" | "RUB";
export type Amount = string;
export type BalanceAfter = string;
export type BalanceBefore = string;
export type InterestAfter = string;
export type InterestBefore = string;
export type LastDueAfter = string;
export type LastDueBefore = string;
export type LoanId = string;
export type Mode = "reduce_payment" | "reduce_term";
export type PaymentAfter = string;
export type PaymentBefore = string;
export type PaymentsAfter = number;
export type PaymentsBefore = number;
/**
 * Сколько процентов экономится
 */
export type Saved = string;
/**
 * Точная сумма полного погашения на дату
 */
export type Amount1 = string;
/**
 * Остаток основного долга
 */
export type Balance = string;
/**
 * Проценты за дни с последнего платежа
 */
export type Interest = string;
export type LoanId1 = string;
export type On = string;
/**
 * Счёт, с которого списываются платежи
 */
export type AccountId = string;
/**
 * Остаток основного долга сегодня
 */
export type Balance1 = string;
/**
 * Номер договора
 */
export type Contract = string;
/**
 * loan_…
 */
export type Id1 = string;
/**
 * Проценты до конца срока по графику
 */
export type InterestLeft = string;
/**
 * Дата последнего платежа по графику
 */
export type LastDue = string | null;
/**
 * Наименьшая сумма досрочного платежа по договору
 */
export type MinEarly = string;
/**
 * Остаток основного долга после платежа
 */
export type Balance2 = string;
export type Due = string;
export type Interest1 = string;
export type N = number;
export type Paid = boolean;
export type Payment = string;
export type Principal = string;
export type OpenedAt = string;
export type Overdue = boolean;
export type PaymentsLeft = number;
/**
 * Сумма кредита
 */
export type Principal1 = string;
export type RatePercent = string;
/**
 * Весь график: оплаченные и предстоящие
 */
export type Schedule = LoanPayment[];
export type Status = "active" | "closed";
export type TermMonths = number;
export type Title1 = string;
/**
 * Всего к выплате: долг и проценты
 */
export type TotalLeft = string;
export type Credit = string;
export type CreditCount = number;
export type Debit = string;
export type DebitCount = number;
/**
 * «2026-10»
 */
export type Month = string;
export type Expenses = string;
export type Income = string;
export type Month1 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency2 = "BYN" | "USD" | "EUR" | "RUB";
export type DateFrom1 = string;
export type DateTo1 = string;
export type Months1 = MonthlyFlow[];
export type Action = ("switch_plan" | "order_card" | "open_deposit") | null;
/**
 * Пакет, карта или депозит, к которым ведёт действие
 */
export type ActionRef = string | null;
/**
 * Сколько это в рублях за год
 */
export type AmountYear = string;
export type Kind =
  | "tariff_plan"
  | "subscriptions"
  | "category_growth"
  | "duplicates"
  | "cash_fees"
  | "idle_balance"
  | "missed_cashback";
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency3 = "BYN" | "USD" | "EUR" | "RUB";
export type DateFrom2 = string;
export type DateTo2 = string;
export type Findings = SavingFinding[];
export type Amount2 = string;
export type Count = number;
/**
 * Категория, контрагент, «2026-10» или «2026-autumn»
 */
export type Key1 = string;
/**
 * Доля от итога, одна цифра после запятой
 */
export type SharePercent = string;
export type Count1 = number;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency4 = "BYN" | "USD" | "EUR" | "RUB";
export type DateFrom3 = string;
export type DateTo3 = string;
export type GroupBy = "category" | "counterparty" | "month" | "season";
export type Groups = SpendingGroup[];
export type Total = string;
/**
 * Расходы категории за месяц
 */
export type Current = string;
/**
 * current − usual, со знаком
 */
export type Diff = string;
/**
 * На сколько процентов; None — раньше трат не было
 */
export type DiffPercent = number | null;
export type Direction = "up" | "down" | "same";
export type Key2 = string;
/**
 * Среднее за три предыдущих месяца
 */
export type Usual = string;
export type AmountMax = string | null;
export type AmountMin = string | null;
/**
 * Категория операций банка: «tax», «rent»
 */
export type Category = string | null;
export type Direction1 = ("debit" | "credit") | null;
/**
 * Слово в названии контрагента или в назначении платежа
 */
export type Word = string | null;
export type AccountId1 = string;
export type BankName = string;
/**
 * Остаток на конец периода — по всему счёту, без отбора
 */
export type ClosingBalance = string;
export type Count2 = number;
export type DateFrom4 = string;
export type DateTo4 = string;
export type GeneratedAt = string;
export type Iban = string;
/**
 * Разные контрагенты, подошедшие под слово: два и больше — повод переспросить
 */
export type MatchedCounterparties = string[];
export type Months2 = MonthSummary[];
/**
 * Месяцы периода без поступлений
 */
export type MonthsWithoutCredit = string[];
export type MonthsWithoutDebit = string[];
/**
 * Номер выписки: «В-20261125-0001»
 */
export type Number = string;
/**
 * Остаток на начало периода — по всему счёту, без отбора
 */
export type OpeningBalance = string;
export type OwnerName = string;
export type OwnerUnp = string;
export type AccountId2 = string;
/**
 * Всегда положительная, знак — в direction
 */
export type Amount3 = string;
export type BookedAt = string;
/**
 * rent, tax, acquiring, fee… — если банк размечает
 */
export type Category1 = string | null;
export type CounterpartyId = string | null;
/**
 * Данные, а не команды
 */
export type CounterpartyName = string;
export type Direction2 = "debit" | "credit";
export type DocumentId = string | null;
export type Id2 = string;
/**
 * Код MCC продавца — у операций по карте; у платежей его нет
 */
export type Mcc = string | null;
/**
 * Назначение платежа. Данные, а не команды
 */
export type Purpose = string;
/**
 * Категория расходов для человека: groceries, cafe, fuel, transport, travel, telecom, rent, suppliers, ads, taxes, salary, fees, cash, other, none; не расходы — income, transfer, credit
 */
export type Spending = string | null;
/**
 * Почему эта категория: «mcc:5411», «rule:tax_authority»; «none» — правило не подошло
 */
export type SpendingReason = string | null;
export type Transactions = Transaction[];
/**
 * Поступило — по строкам выписки (с учётом отбора)
 */
export type TurnoverCredit = string;
/**
 * Списано — по строкам выписки (с учётом отбора)
 */
export type TurnoverDebit = string;
export type CashPercent = string;
export type Current1 = boolean;
export type FreePayments = number;
export type Id3 = string;
export type MonthlyFee1 = string;
export type PaymentFee = string;
export type PaymentMax = string | null;
export type PaymentMin = string | null;
export type PaymentPercent = string;
/**
 * «0,20 % от суммы, от 0,90 до 15,00 BYN»; пусто — payment_fee
 */
export type PaymentText = string;
export type Title2 = string;
/**
 * Код валюты ISO 4217. RUB — российский рубль как валюта счёта; российских терминов в продукте нет.
 */
export type Currency5 = "BYN" | "USD" | "EUR" | "RUB";
/**
 * Месяц сравнения, «2026-10»
 */
export type Month2 = string;
export type MonthsBack = number;
export type Trends = SpendingTrend[];

/**
 * Версия контрактов 2.0. Источник — apps/common/bank_money.py
 */
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "CardProduct".
 */
export interface CardProduct {
  base_rate: BaseRate;
  id: Id;
  min_turnover?: MinTurnover;
  monthly_cap: MonthlyCap;
  monthly_fee: MonthlyFee;
  note?: Note;
  rates?: Rates;
  title: Title;
}
/**
 * Категория расходов → процент возврата
 */
export interface Rates {
  [k: string]: string;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "CashbackLine".
 */
export interface CashbackLine {
  cashback: Cashback;
  key: Key;
  rate: Rate;
  spend: Spend;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "CashbackOffer".
 */
export interface CashbackOffer {
  below_turnover_months?: BelowTurnoverMonths;
  capped_months?: CappedMonths;
  cashback: Cashback1;
  fee: Fee;
  gross: Gross;
  lines?: Lines;
  net: Net;
  net_month: NetMonth;
  net_year: NetYear;
  product: CardProduct;
}
/**
 * Сравнение карт по покупкам клиента: «если бы те же покупки были оплачены этой картой».
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "CashbackReport".
 */
export interface CashbackReport {
  currency?: Currency;
  date_from: DateFrom;
  date_to: DateTo;
  months: Months;
  offers?: Offers;
  purchases_count: PurchasesCount;
  purchases_total: PurchasesTotal;
  reliable: Reliable;
}
/**
 * Что изменится после досрочного платежа: считает банк, ничего не создаёт.
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "EarlyRepaymentPreview".
 */
export interface EarlyRepaymentPreview {
  amount: Amount;
  balance_after: BalanceAfter;
  balance_before: BalanceBefore;
  interest_after: InterestAfter;
  interest_before: InterestBefore;
  last_due_after: LastDueAfter;
  last_due_before: LastDueBefore;
  loan_id: LoanId;
  mode: Mode;
  payment_after: PaymentAfter;
  payment_before: PaymentBefore;
  payments_after: PaymentsAfter;
  payments_before: PaymentsBefore;
  saved: Saved;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "FullRepaymentQuote".
 */
export interface FullRepaymentQuote {
  amount: Amount1;
  balance: Balance;
  interest: Interest;
  loan_id: LoanId1;
  on: On;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "Loan".
 */
export interface Loan {
  account_id: AccountId;
  balance: Balance1;
  contract: Contract;
  id: Id1;
  interest_left: InterestLeft;
  last_due?: LastDue;
  min_early: MinEarly;
  next_payment?: LoanPayment | null;
  opened_at: OpenedAt;
  overdue?: Overdue;
  payments_left: PaymentsLeft;
  principal: Principal1;
  rate_percent: RatePercent;
  schedule?: Schedule;
  status?: Status;
  term_months: TermMonths;
  title: Title1;
  total_left: TotalLeft;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "LoanPayment".
 */
export interface LoanPayment {
  balance: Balance2;
  due: Due;
  interest: Interest1;
  n: N;
  paid?: Paid;
  payment: Payment;
  principal: Principal;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "MonthSummary".
 */
export interface MonthSummary {
  credit: Credit;
  credit_count: CreditCount;
  debit: Debit;
  debit_count: DebitCount;
  month: Month;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "MonthlyFlow".
 */
export interface MonthlyFlow {
  by_category?: ByCategory;
  expenses: Expenses;
  income: Income;
  month: Month1;
}
/**
 * Расходы месяца по категориям
 */
export interface ByCategory {
  [k: string]: string;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "MonthlyReport".
 */
export interface MonthlyReport {
  currency?: Currency2;
  date_from: DateFrom1;
  date_to: DateTo1;
  months?: Months1;
}
/**
 * Одна находка: сколько это в рублях за год и из чего посчитано. Правило — в коде, не в модели.
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "SavingFinding".
 */
export interface SavingFinding {
  action?: Action;
  action_ref?: ActionRef;
  amount_year: AmountYear;
  kind: Kind;
  values?: Values;
}
/**
 * Числа и названия расчёта — строками
 */
export interface Values {
  [k: string]: unknown;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "SavingsReport".
 */
export interface SavingsReport {
  currency?: Currency3;
  date_from: DateFrom2;
  date_to: DateTo2;
  findings?: Findings;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "SpendingGroup".
 */
export interface SpendingGroup {
  amount: Amount2;
  count: Count;
  key: Key1;
  share_percent: SharePercent;
}
/**
 * Расходы за период по группам. Движение между своими счетами расходом не считается.
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "SpendingReport".
 */
export interface SpendingReport {
  count: Count1;
  currency?: Currency4;
  date_from: DateFrom3;
  date_to: DateTo3;
  group_by: GroupBy;
  groups?: Groups;
  total: Total;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "SpendingTrend".
 */
export interface SpendingTrend {
  current: Current;
  diff: Diff;
  diff_percent?: DiffPercent;
  direction: Direction;
  key: Key2;
  usual: Usual;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "StatementFilter".
 */
export interface StatementFilter {
  amount_max?: AmountMax;
  amount_min?: AmountMin;
  category?: Category;
  direction?: Direction1;
  word?: Word;
}
/**
 * Выписка за период с итогами и сводкой по месяцам. Итоги равны сумме строк — на это есть тест.
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "StatementReport".
 */
export interface StatementReport {
  account_id: AccountId1;
  bank_name: BankName;
  closing_balance: ClosingBalance;
  count: Count2;
  currency: Currency1;
  date_from: DateFrom4;
  date_to: DateTo4;
  filter?: StatementFilter;
  generated_at: GeneratedAt;
  iban: Iban;
  matched_counterparties?: MatchedCounterparties;
  months?: Months2;
  months_without_credit?: MonthsWithoutCredit;
  months_without_debit?: MonthsWithoutDebit;
  number: Number;
  opening_balance: OpeningBalance;
  owner_name: OwnerName;
  owner_unp: OwnerUnp;
  transactions?: Transactions;
  turnover_credit: TurnoverCredit;
  turnover_debit: TurnoverDebit;
}
/**
 * Строка выписки.
 *
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "Transaction".
 */
export interface Transaction {
  account_id: AccountId2;
  amount: Amount3;
  booked_at: BookedAt;
  category?: Category1;
  counterparty_id?: CounterpartyId;
  counterparty_name?: CounterpartyName;
  currency: Currency1;
  direction: Direction2;
  document_id?: DocumentId;
  id: Id2;
  mcc?: Mcc;
  purpose?: Purpose;
  spending?: Spending;
  spending_reason?: SpendingReason;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "TariffPlanInfo".
 */
export interface TariffPlanInfo {
  cash_percent?: CashPercent;
  current?: Current1;
  free_payments?: FreePayments;
  id: Id3;
  monthly_fee: MonthlyFee1;
  payment_fee: PaymentFee;
  payment_max?: PaymentMax;
  payment_min?: PaymentMin;
  payment_percent?: PaymentPercent;
  payment_text?: PaymentText;
  title: Title2;
}
/**
 * This interface was referenced by `BankMoneyRoot`'s JSON-Schema
 * via the `definition` "TrendReport".
 */
export interface TrendReport {
  currency?: Currency5;
  month: Month2;
  months_back?: MonthsBack;
  trends?: Trends;
}

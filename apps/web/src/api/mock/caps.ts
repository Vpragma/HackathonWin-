// Возможности двух учебных банков — ответ GET /v1/capabilities как есть (договор work/helpers/bank-b-contract.md, 5).
// Заглушка отдаёт их через тот же разбор, что и ответ настоящего банка.
import type { BankId } from "../../bankChoice";

interface RawFeature {
  key: string;
  title: string;
  genitive: string;
  offer?: string;
  ask?: string;
  instead?: string[];
}

const FEATURES: RawFeature[] = [
  { key: "payments", title: "Платежи", genitive: "платежей" },
  { key: "budget", title: "Платежи в бюджет", genitive: "платежей в бюджет" },
  { key: "invoices", title: "Счета на оплату", genitive: "счетов на оплату" },
  { key: "counterparties", title: "Получатели", genitive: "справочника получателей" },
  { key: "statements", title: "Выписка", genitive: "выписки" },
  { key: "analytics", title: "Расходы по категориям", genitive: "отчётов по расходам", ask: "Сколько я потратил в этом месяце?" },
  { key: "cards", title: "Бизнес-карты", genitive: "бизнес-карт", ask: "Какие карты можно оформить?" },
  { key: "tariff_plans", title: "Пакеты услуг", genitive: "пакетов услуг", ask: "Смени пакет услуг" },
  { key: "salary", title: "Выплаты сотрудникам", genitive: "выплат сотрудникам" },
  { key: "batch", title: "Пакет платежей", genitive: "пакета платежей" },
  { key: "schedules", title: "Регулярные платежи", genitive: "регулярных платежей" },
  { key: "templates", title: "Шаблоны платежей", genitive: "шаблонов платежей" },
  { key: "acquiring", title: "Эквайринг", genitive: "эквайринга" },
  { key: "certificates", title: "Справки", genitive: "справок" },
  { key: "deposits", title: "Депозиты", genitive: "депозитов", ask: "Какие есть депозиты?", instead: ["overdraft", "cards", "tariff_plans"] },
  { key: "fx", title: "Покупка и продажа валюты", genitive: "валюты и курсов", ask: "Какой курс доллара?" },
  { key: "credits", title: "Кредиты", genitive: "кредитов", ask: "Какой кредит мне доступен?", instead: ["overdraft"] },
  { key: "overdraft", title: "Овердрафт к счёту", genitive: "овердрафта к счёту", ask: "Сколько у меня по овердрафту?", instead: ["credit_request"] },
  { key: "credit_request", title: "Заявка на овердрафт и кредит", genitive: "заявок на кредит", ask: "Какой овердрафт мне доступен?", instead: ["overdraft"] },
  { key: "phone_codes", title: "Код подписи в Telegram", genitive: "кодов подписи в Telegram" },
];

const MISSING: Record<BankId, string[]> = { a: ["overdraft"], b: ["deposits", "fx", "credits", "credit_request", "phone_codes"] };
const features = (bank: BankId) => FEATURES.map((f) => ({ ...f, available: !MISSING[bank].includes(f.key) }));

export const CAPS: Record<BankId, unknown> = {
  a: {
    bank: { name: "Банк Вежа", code: "XUCB", bic: "XUCBBY2X" },
    features: features("a"),
    fees: [
      { code: "PAY_SAME_BANK", title: "Платёж внутри банка", text: "без комиссии" },
      { code: "PAY_OTHER_BANK", title: "Платёж в другой банк", text: "1,20 BYN" },
      { code: "PAY_URGENT", title: "Срочный платёж в другой банк", text: "2,50 BYN" },
      { code: "PERSONAL_INCOME", title: "Перевод на личную карту ИП", text: "0,5 % от суммы, от 1,00 до 15,00 BYN" },
      { code: "SALARY", title: "Зачисление зарплаты по ведомости", text: "без комиссии" },
    ],
    limits: { single: "20000.00", daily: "30000.00", monthly: "150000.00", currency: "BYN" },
    required_fields: [],
    documents: {
      payment_order: "Платёжное поручение",
      budget_payment: "Платёж в бюджет",
      own_transfer: "Перевод между своими счетами",
      salary: "Выплата сотрудникам",
      payment_batch: "Пакет платежей",
      payment_schedule: "Регулярный платёж",
      payment_template: "Шаблон платежа",
      card_action: "Действие с картой",
      request: "Заявка",
      counterparty_card: "Новый контрагент",
      invoice_issue: "Счёт на оплату",
    },
    numbering: { text: "по порядку", example: "57" },
  },
  b: {
    bank: { name: "Банк Брама", code: "XBRM", bic: "XBRMBY2X" },
    features: features("b"),
    fees: [
      { code: "PAY_SAME_BANK", title: "Платёж внутри банка", text: "0,30 BYN" },
      { code: "PAY_OTHER_BANK", title: "Платёж в другой банк", text: "0,20 % от суммы, от 0,90 до 15,00 BYN" },
      { code: "PAY_URGENT", title: "Срочный платёж в другой банк", text: "0,50 % от суммы, от 3,00 до 40,00 BYN" },
      { code: "PERSONAL_INCOME", title: "Перевод на личную карту ИП", text: "1,50 BYN" },
      { code: "SALARY", title: "Зарплатный реестр", text: "0,10 % от суммы, от 1,00 до 30,00 BYN" },
    ],
    limits: { single: "3000.00", daily: "6000.00", monthly: null, currency: "BYN" },
    required_fields: [
      {
        field: "purpose_code",
        title: "Код назначения платежа",
        documents: ["payment_order"],
        choices: [
          { code: "2101", title: "Товары и материалы", words: ["товар", "материал"] },
          { code: "2203", title: "Услуги и работы", words: ["услуг", "работ"] },
          { code: "2305", title: "Аренда", words: ["аренд"] },
          { code: "2407", title: "Связь и коммунальные платежи", words: ["связ", "интернет"] },
          { code: "2609", title: "Прочие платежи", words: ["прочее"] },
        ],
      },
    ],
    documents: {
      payment_order: "Платёжная инструкция",
      budget_payment: "Инструкция в бюджет",
      own_transfer: "Внутренний перевод",
      salary: "Зарплатный реестр",
      payment_batch: "Сводная инструкция",
      payment_schedule: "Постоянная инструкция",
      payment_template: "Образец платежа",
      card_action: "Распоряжение по карте",
      request: "Обращение в банк",
      counterparty_card: "Карточка получателя",
      invoice_issue: "Счёт покупателю",
    },
    numbering: { text: "год, месяц и порядковый номер", example: "26110047" },
  },
};

/** Овердрафт есть только у банка Б (GET /v1/overdraft); у банка А — 404. */
export const OVERDRAFT: Record<BankId, unknown> = {
  a: null,
  b: {
    account_id: "acc_b_main",
    limit: "3000.00",
    used: "0.00",
    available: "3000.00",
    max_limit: "8000.00",
    rate_percent: "13.9",
    debt_due: null,
    status: "active",
    currency: "BYN",
  },
};

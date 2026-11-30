// Данные заглушки второго учебного банка (договор work/helpers/bank-b-contract.md, раздел 4). Все люди, компании, УНП
// и счета вымышлены; код банка XBRM несуществующий, контрольные суммы IBAN и УНП верные. Суммы — строками, как в API.
import type { DemoProfile } from "../bank";
import type { Balance, Counterparty, Document, Transaction } from "../../contracts/bank";
import type { Card } from "../../contracts/bank_wave2";
import type { CardProduct, TariffPlanInfo } from "../../contracts/bank_money";
import type { Dataset } from "./data";
import { fromKopecks, toKopecks } from "./kopecks";

const AS_OF = "2026-11-25T10:00:00+03:00";
const BANK = "Банк Брама";
const OWN = "XBRMBY2X";
const ACC = "acc_b_main";
const IBAN = "BY02XBRM30130000000600010001";
const CARD = "**** 6157";

const cp = (id: string, name: string, unp: string, iban: string, bic: string, bank_name: string, payments_count: number): Counterparty => ({ id, name, unp, iban, bic, bank_name, payments_count });

export const GURKO = cp("cp_b_gurko_p", "ИП Гурко Павел Андреевич", "996000053", "BY48XBRM30130000000600060001", OWN, BANK, 13);
const GURKO_A = cp("cp_b_gurko_a", "ИП Гурко Андрей Павлович", "996000066", "BY23XUCB30130000000600070001", "XUCBBY2X", "Банк «Вежа»", 3);
const FARM = cp("cp_b_lapafarm", "ООО «Лапа-Фарм»", "996000025", "BY97XYAS30120000000600020001", "XYASBY2X", "Банк «Ясень»", 10);
const SNAB = cp("cp_b_lapafarmsnab", "ООО «Лапа-ФармСнаб»", "996000038", "BY20XPUS30120000000600030001", "XPUSBY2X", "Банк «Пуща»", 6);
const FOOD = cp("cp_b_sytyhvost", "ООО «Сытый хвост»", "996000040", "BY98XZOR30120000000600040001", "XZORBY2X", "Банк «Зорка»", 9);
const LAB = cp("cp_b_zoodiagnost", "ЧУП «ЗооДиагност»", "996000079", "BY49XZOR30120000000600050001", "XZORBY2X", "Банк «Зорка»", 9);
const NET = cp("cp_b_nitsvyaz", "ООО «Нить-Связь»", "996000081", "BY66XPUS30120000000600080001", "XPUSBY2X", "Банк «Пуща»", 13);
const BOOKS = cp("cp_b_pchelka", "ООО «Пчёлка-Учёт»", "996000094", "BY45XYAS30120000000600090001", "XYASBY2X", "Банк «Ясень»", 13);
const FSZN = cp("cp_b_fszn", "Отдел ФСЗН Ленинского района г. Гродно", "996000132", "BY40XKAZ36020000000600130001", "XKAZBY2X", "Учебное казначейство", 13);
const OWN_CARD = cp("cp_b_own_card", "Жданович Елена Сергеевна (личная карта)", "996000012", "BY19XBRM30140000000600140001", OWN, BANK, 12);

const CODES: Record<string, string> = {
  "2101": "Товары и материалы",
  "2203": "Услуги и работы",
  "2305": "Аренда",
  "2407": "Связь и коммунальные платежи",
  "2609": "Прочие платежи",
  "1101": "Налоги, сборы и взносы",
};

export const codeTitle = (code: string): string => CODES[code] ?? "";

interface Row {
  n: number;
  type?: Document["type"];
  title?: string;
  status: Document["status"];
  day: string;
  amount: string;
  fee: string;
  payee: Counterparty;
  purpose: string;
  code?: string;
  via?: Document["created_via"];
  flags?: string[];
}

const PATH: Document["status"][] = ["DRAFT", "AWAITING_SIGNATURE", "SIGNED", "ACCEPTED", "EXECUTED"];

/** Документ банка Б: название, номер «год, месяц, порядковый» и код назначения — из данных банка. */
function doc(r: Row): Document {
  const at = `${r.day}T10:15:00+03:00`;
  const steps: Document["status"][] = r.status === "REJECTED" ? ["DRAFT", "SIGNED", "REJECTED"] : PATH.slice(0, PATH.indexOf(r.status) + 1);
  return {
    id: `doc_b_${r.n}`,
    number: String(r.n),
    type: r.type ?? "payment_order",
    title: r.title ?? "Платёжная инструкция",
    status: r.status,
    amount: r.amount,
    currency: "BYN",
    fee: r.fee,
    total_debit: fromKopecks(toKopecks(r.amount) + toKopecks(r.fee)),
    fingerprint: `fp_b_${r.n}_v1`,
    fingerprint_short: `${String(r.n).slice(-3)}B-7C21`,
    created_via: r.via ?? "agent",
    confirmation: "code",
    created_at: at,
    payer: { account_id: ACC, iban: IBAN, name: "ИП Жданович Е. С.", unp: "996000012" },
    payee: r.payee,
    fields: { from_account_id: ACC, counterparty_id: r.payee.id, amount: r.amount, currency: "BYN", purpose: r.purpose, purpose_code: r.code ?? null },
    details: r.code ? { purpose_code_title: codeTitle(r.code) } : {},
    flags: (r.flags ?? []) as Document["flags"],
    status_history: steps.map((status) => ({ status, at })),
  };
}

const DOCS: Row[] = [
  { n: 26110046, status: "AWAITING_SIGNATURE", day: "2026-11-25", amount: "186.40", fee: "0.90", payee: SNAB, purpose: "Оплата за шприцы и бинты по накладной № 71. В т. ч. НДС 20 % — 31,07", code: "2101" },
  { n: 26110045, status: "DRAFT", day: "2026-11-24", amount: "95.00", fee: "0.90", payee: GURKO_A, purpose: "Настройка стерилизатора по заявке № Р-47. Без НДС", code: "2203" },
  { n: 26110044, status: "REJECTED", day: "2026-11-24", amount: "287.50", fee: "0.90", payee: LAB, purpose: "Оплата по счёту № 233 за лабораторные исследования. В т. ч. НДС 20 % — 47,92", code: "2203", via: "web" },
  { n: 26110041, type: "budget_payment", title: "Инструкция в бюджет", status: "EXECUTED", day: "2026-11-20", amount: "921.00", fee: "0.00", payee: FSZN, purpose: "Обязательные страховые взносы за работников за октябрь 2026", code: "1101" },
  { n: 26110038, type: "own_transfer", title: "Внутренний перевод", status: "EXECUTED", day: "2026-11-19", amount: "1500.00", fee: "1.50", payee: OWN_CARD, purpose: "Перевод собственных средств индивидуального предпринимателя на личную карту", via: "web" },
  { n: 26110031, status: "EXECUTED", day: "2026-11-17", amount: "1087.40", fee: "2.17", payee: FARM, purpose: "Оплата по счёту № 1168 от 12.11.2026 за ветеринарные препараты и вакцины", code: "2101" },
  { n: 26110024, status: "EXECUTED", day: "2026-11-11", amount: "220.00", fee: "0.90", payee: BOOKS, purpose: "Бухгалтерское сопровождение за октябрь 2026. Без НДС", code: "2203" },
  { n: 26110022, status: "EXECUTED", day: "2026-11-09", amount: "48.90", fee: "0.90", payee: NET, purpose: "Услуги связи и интернета за октябрь 2026. Без НДС", code: "2407" },
  { n: 26110007, status: "EXECUTED", day: "2026-11-04", amount: "800.00", fee: "0.30", payee: GURKO, purpose: "Аренда кабинета по договору № 5-К от 16.01.2023 за ноябрь 2026. Без НДС", code: "2305" },
  { n: 26100052, status: "EXECUTED", day: "2026-10-29", amount: "587.00", fee: "1.17", payee: FOOD, purpose: "Оплата по счёту № СХ-398 от 24.10.2026 за корма для животных", code: "2101" },
];

type Tx = [day: string, dir: "debit" | "credit", amount: string, who: string, purpose: string, spending: string, doc?: string];

const TX: Tx[] = [
  ["2026-11-25", "credit", "318.42", "Эквайринг, терминал 6157-1", "Зачисление по эквайрингу за 24.11.2026, операций: 9", "income"],
  ["2026-11-25", "debit", "62.30", "АЗС «Гарадзенская»", `Оплата картой ${CARD}, Гродно`, "fuel"],
  ["2026-11-24", "debit", "29.00", BANK, "Плата за пакет услуг «Ворота» за ноябрь 2026", "fees"],
  ["2026-11-24", "credit", "287.16", "Эквайринг, терминал 6157-1", "Зачисление по эквайрингу за 23.11.2026, операций: 8", "income"],
  ["2026-11-24", "debit", "24.80", "Кафе «Прыпынак»", `Оплата картой ${CARD}, Гродно`, "cafe"],
  ["2026-11-23", "credit", "604.75", "Эквайринг, терминал 6157-1", "Зачисление по эквайрингу за 20–22.11.2026, операций: 21", "income"],
  ["2026-11-20", "debit", "921.00", FSZN.name, "Обязательные страховые взносы за работников за октябрь 2026", "taxes", "doc_b_26110041"],
  ["2026-11-20", "credit", "1460.00", "ООО «Конный двор „Седло“»", "Оплата по счёту № Б-26/112 за ветеринарные услуги. Без НДС", "income"],
  ["2026-11-19", "debit", "1500.00", OWN_CARD.name, "Перевод собственных средств на личную карту", "transfer", "doc_b_26110038"],
  ["2026-11-19", "credit", "312.08", "Эквайринг, терминал 6157-1", "Зачисление по эквайрингу за 18.11.2026, операций: 10", "income"],
  ["2026-11-17", "debit", "1087.40", FARM.name, "Оплата по счёту № 1168 за ветеринарные препараты и вакцины", "suppliers", "doc_b_26110031"],
  ["2026-11-17", "debit", "2.17", BANK, "Комиссия за платёжную инструкцию № 26110031", "fees"],
  ["2026-11-11", "debit", "220.00", BOOKS.name, "Бухгалтерское сопровождение за октябрь 2026. Без НДС", "suppliers", "doc_b_26110024"],
  ["2026-11-09", "debit", "48.90", NET.name, "Услуги связи и интернета за октябрь 2026. Без НДС", "telecom", "doc_b_26110022"],
  ["2026-11-08", "debit", "64.00", "Объявления «Дошка»", `Оплата картой ${CARD}`, "ads"],
  ["2026-11-06", "debit", "27.50", "Мобильная связь «Гук»", `Оплата картой ${CARD}`, "telecom"],
  ["2026-11-05", "debit", "41.65", "Магазин «Крама»", `Оплата картой ${CARD}, Гродно`, "groceries"],
  ["2026-11-04", "debit", "800.00", GURKO.name, "Аренда кабинета по договору № 5-К от 16.01.2023 за ноябрь 2026. Без НДС", "rent", "doc_b_26110007"],
  ["2026-11-04", "debit", "0.30", BANK, "Комиссия за платёжную инструкцию № 26110007", "fees"],
  ["2026-10-29", "debit", "587.00", FOOD.name, "Оплата по счёту № СХ-398 за корма для животных", "suppliers", "doc_b_26100052"],
  ["2026-10-21", "credit", "1160.00", "КФХ «Рыжая грива»", "Оплата по счёту № Б-26/098 за вакцинацию и осмотр животных", "income"],
  ["2026-10-13", "debit", "58.40", "АЗС «Гарадзенская»", `Оплата картой ${CARD}, Гродно`, "fuel"],
  ["2026-09-29", "debit", "570.80", FOOD.name, "Оплата по счёту № СХ-388 за корма для животных", "suppliers"],
  ["2026-09-16", "credit", "730.00", "ООО «Питомник „Хвостики“»", "Оплата по счёту № Б-26/081 за осмотр и прививки", "income"],
];

/** Остаток с лимитом овердрафта (поле `overdraft` договора): он уже в «доступно». */
export type BalanceWithOverdraft = Balance & { overdraft?: string | null };

const balance = (account_id: string, rest: string, available: string, overdraft: string | null): BalanceWithOverdraft => ({
  account_id,
  currency: "BYN",
  balance: rest,
  available,
  blocked: "0.00",
  as_of: AS_OF,
  overdraft,
});

function main(): Dataset {
  return {
    client: { id: "cl_b_main", name: "Индивидуальный предприниматель Жданович Елена Сергеевна", short_name: "ИП Жданович Е. С.", unp: "996000012" },
    accounts: [
      { id: ACC, iban: IBAN, currency: "BYN", kind: "current", title: "Текущий счёт BYN", status: "active", is_default: true, balance: balance(ACC, "6412.30", "9412.30", "3000.00") },
    ],
    transactions: TX.map(([booked_at, direction, amount, counterparty_name, purpose, spending, document_id], i): Transaction => ({
      id: `tr_b_${String(i + 1).padStart(2, "0")}`,
      account_id: ACC,
      booked_at,
      direction,
      amount,
      currency: "BYN",
      counterparty_name,
      purpose,
      spending: spending as Transaction["spending"],
      document_id,
    })),
    documents: DOCS.map(doc),
    counterparties: [GURKO, GURKO_A, FARM, SNAB, FOOD, LAB, NET, BOOKS, FSZN],
    phone: [],
    obligations: [
      { id: "obl_b_fszn", kind: "fszn", title: "Взносы в ФСЗН за работников за ноябрь 2026", amount: "921.00", currency: "BYN", due_date: "2026-12-25", recipient_id: FSZN.id, status: "upcoming" },
      { id: "obl_b_tax", kind: "tax", title: "Подоходный налог с зарплаты работников за ноябрь 2026", amount: "342.00", currency: "BYN", due_date: "2026-12-07", recipient_id: "cp_b_imns", status: "upcoming" },
    ],
    invoices: [
      { id: "inv_b_1184", direction: "incoming", number: "1184", issued_at: "2026-11-18", due_date: "2026-11-30", counterparty_id: FARM.id, amount: "742.60", currency: "BYN", description: "Вакцины и препараты", status: "unpaid" },
      { id: "inv_b_417", direction: "incoming", number: "СХ-417", issued_at: "2026-11-20", due_date: "2026-11-27", counterparty_id: FOOD.id, amount: "564.00", currency: "BYN", description: "Корма для животных", status: "unpaid" },
    ],
  };
}

function second(): Dataset {
  const id = "acc_b_second";
  return {
    client: { id: "cl_b_second", name: "Индивидуальный предприниматель Соколовская Марина Юрьевна", short_name: "ИП Соколовская М. Ю.", unp: "996000145" },
    accounts: [
      { id, iban: "BY84XBRM30130000000610010001", currency: "BYN", kind: "current", title: "Текущий счёт BYN", status: "active", is_default: true, balance: balance(id, "1874.20", "1874.20", null) },
    ],
    transactions: [
      { id: "tr_bs_1", account_id: id, booked_at: "2026-11-11", direction: "credit", amount: "795.00", currency: "BYN", counterparty_name: BANK, purpose: "Зачисление платежей ЕРИП (АИС «Расчёт») за 11.11.2026" },
    ],
    documents: [],
    counterparties: [],
    phone: [],
  };
}

export function freshDataB(): Record<DemoProfile, Dataset> {
  return { main: main(), second: second() };
}

export const CARDS_B: Card[] = [
  { id: "card_b_6157", account_id: ACC, title: "Карта «Кошель»", masked_number: CARD, holder: "ELENA ZHDANOVICH", status: "active", expires: "04/29", daily_limit: "1500.00", daily_used: "62.30", currency: "BYN" },
];

export const CARD_PRODUCTS_B: CardProduct[] = [
  { id: "cardp_path", title: "Карта «Тропинка»", rates: { fuel: "4", transport: "3" }, base_rate: "0.5", monthly_cap: "35.00", monthly_fee: "3.90", min_turnover: "0.00", note: "Топливо и транспорт" },
  { id: "cardp_counter", title: "Карта «Прилавок»", rates: { groceries: "3", cafe: "2" }, base_rate: "0.3", monthly_cap: "20.00", monthly_fee: "0.00", min_turnover: "0.00", note: "Продукты и кафе, без платы за обслуживание" },
  { id: "cardp_sign", title: "Карта «Вывеска»", rates: { ads: "5", telecom: "4" }, base_rate: "0.5", monthly_cap: "60.00", monthly_fee: "7.50", min_turnover: "150.00", note: "Реклама и связь при обороте от 150,00 BYN в месяц" },
  { id: "cardp_purse", title: "Карта «Кошель»", rates: {}, base_rate: "1", monthly_cap: "25.00", monthly_fee: "0.00", min_turnover: "0.00", note: "Один процент на все покупки, без платы за обслуживание" },
];

/** Пакет услуг с комиссией процентом: поля payment_* появились в договоре вместе со вторым банком. */
export type PlanWithPercent = TariffPlanInfo & { payment_text?: string };

export const PLANS_B: PlanWithPercent[] = [
  { id: "plan_gate", title: "Калитка", monthly_fee: "0.00", payment_fee: "0.00", free_payments: 0, cash_percent: "2", current: false, payment_text: "0,40 % от суммы, от 1,50 до 25,00 BYN" },
  { id: "plan_yard", title: "Ворота", monthly_fee: "29.00", payment_fee: "0.00", free_payments: 0, cash_percent: "1.5", current: true, payment_text: "0,20 % от суммы, от 0,90 до 15,00 BYN" },
  { id: "plan_fort", title: "Крепость", monthly_fee: "69.00", payment_fee: "0.00", free_payments: 0, cash_percent: "1", current: false, payment_text: "0,08 % от суммы, от 0,50 до 8,00 BYN" },
];

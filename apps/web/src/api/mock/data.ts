// Данные заглушки по контракту apps/common. Все люди, компании, УНП и счета вымышлены; код банка XUCB
// несуществующий, контрольные суммы IBAN и УНП верные. Суммы — строками, как в API.
import type { DemoProfile } from "../bank";
import type { Account, ClientProfile, Counterparty, Document, Invoice, Obligation, PhoneMessage, Transaction } from "../../contracts/bank";

export interface Dataset {
  client: ClientProfile;
  accounts: Account[];
  transactions: Transaction[];
  documents: Document[];
  counterparties: Counterparty[];
  phone: PhoneMessage[];
  obligations?: Obligation[];
  invoices?: Invoice[];
}

const AS_OF = "2026-11-25T10:00:00+03:00";

export const BELMEBEL: Counterparty = {
  id: "cp_belmebel",
  name: "ООО «Белмебельторг»",
  unp: "991000031",
  iban: "BY88XUCB30130000000300010001",
  bic: "XUCBBY2X",
  bank_name: "Банк Вежа",
  payments_count: 6,
};

export const KOVALEV: Counterparty = {
  id: "cp_kovalev",
  name: "ИП Ковалёв С. М.",
  unp: "991000029",
  iban: "BY44XUCB30130000000200010001",
  bic: "XUCBBY2X",
  bank_name: "Банк Вежа",
  payments_count: 11,
};

const SVYAZ: Counterparty = { id: "cp_svyaz", name: "ООО «Связь-Онлайн»", unp: "991000047", iban: "BY21XYAS30120000000400010001", bic: "XYASBY2X", bank_name: "Банк «Ясень»", payments_count: 9 };
const BUH: Counterparty = { id: "cp_buh", name: "ООО «Бухгалтер-Профи»", unp: "991000055", iban: "BY63XYAS30120000000500010001", bic: "XYASBY2X", bank_name: "Банк «Ясень»", payments_count: 4 };
const FSZN: Counterparty = { id: "cp_fszn", name: "Отдел ФСЗН Ленинского района", unp: "991000063", iban: "BY19XKAZ36020000000600010001", bic: "XKAZBY2X", bank_name: "Учебное казначейство", payments_count: 10 };

/** Исполненный платёж прошлых месяцев — чтобы список документов был похож на настоящий (учебные данные). */
function executed(n: number, date: string, amount: string, payee: Counterparty, purpose: string, type: Document["type"] = "payment_order"): Document {
  const at = `${date}T10:15:00+03:00`;
  return {
    id: `doc_${n}`, number: String(n), type, title: type === "budget_payment" ? "Платёж в бюджет" : "Платёжное поручение", status: "EXECUTED",
    amount, currency: "BYN", fee: "0.00", total_debit: amount, fingerprint: `fp_${n}_v1`, fingerprint_short: `${n}A0-0000`,
    created_via: "agent", confirmation: "code",
    payer: { account_id: "acc_byn_main", iban: "BY97XUCB30130000000100010001", name: "ИП Кравченко О. Н.", unp: "991000016" },
    created_at: at,
    fields: { from_account_id: "acc_byn_main", counterparty_id: payee.id, amount, currency: "BYN", purpose },
    payee,
    status_history: [{ status: "DRAFT", at }, { status: "SIGNED", at }, { status: "EXECUTED", at }],
  };
}

function main(): Dataset {
  return {
    client: {
      id: "cl_main",
      name: "Индивидуальный предприниматель Кравченко Ольга Николаевна",
      short_name: "ИП Кравченко О. Н.",
      unp: "991000016",
    },
    accounts: [
      {
        id: "acc_byn_main", iban: "BY97XUCB30130000000100010001", currency: "BYN", kind: "current",
        title: "Расчётный счёт", status: "active", is_default: true,
        balance: { account_id: "acc_byn_main", currency: "BYN", balance: "3870.40", available: "3870.40", blocked: "0.00", as_of: AS_OF },
      },
      {
        id: "acc_usd", iban: "BY93XUCB30130000000100020840", currency: "USD", kind: "currency",
        title: "Валютный счёт", status: "active",
        balance: { account_id: "acc_usd", currency: "USD", balance: "1200.00", available: "1200.00", blocked: "0.00", as_of: AS_OF },
      },
    ],
    transactions: [
      { id: "tr_6", account_id: "acc_byn_main", booked_at: "2026-11-24", direction: "debit", amount: "45.00", currency: "BYN", counterparty_name: "Банк Вежа", purpose: "Комиссия за обслуживание счёта за ноябрь 2026" },
      { id: "tr_5", account_id: "acc_byn_main", booked_at: "2026-11-24", direction: "credit", amount: "1240.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами" },
      { id: "tr_4", account_id: "acc_byn_main", booked_at: "2026-11-21", direction: "credit", amount: "2300.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 112 от 14.11.2026" },
      { id: "tr_3", account_id: "acc_byn_main", booked_at: "2026-10-28", direction: "debit", amount: "800.00", currency: "BYN", counterparty_id: "cp_kovalev", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за октябрь 2026", document_id: "doc_56" },
    ],
    documents: [
      {
        id: "doc_57", number: "57", type: "payment_order", title: "Платёжное поручение", status: "AWAITING_SIGNATURE",
        amount: "1250.00", currency: "BYN", fee: "1.20", total_debit: "1251.20", fingerprint: "fp_57_v1", fingerprint_short: "57A1-B2C3",
        created_via: "agent", confirmation: "code", trace_id: "tr_demo_57",
        payer: { account_id: "acc_byn_main", iban: "BY97XUCB30130000000100010001", name: "ИП Кравченко О. Н.", unp: "991000016" },
        created_at: "2026-11-25T09:58:00+03:00",
        fields: { from_account_id: "acc_byn_main", counterparty_id: "cp_belmebel", amount: "1250.00", currency: "BYN", purpose: "Оплата по счёту № 418 от 20.11.2026 за мебельную фурнитуру" },
        payee: BELMEBEL,
        status_history: [{ status: "DRAFT", at: "2026-11-25T09:58:00+03:00" }, { status: "AWAITING_SIGNATURE", at: "2026-11-25T09:58:05+03:00" }],
      },
      {
        id: "doc_56", number: "56", type: "payment_order", title: "Платёжное поручение", status: "EXECUTED",
        amount: "800.00", currency: "BYN", fee: "0.00", total_debit: "800.00", fingerprint: "fp_56_v1", fingerprint_short: "56D4-E5F6",
        created_via: "web", confirmation: "code",
        payer: { account_id: "acc_byn_main", iban: "BY97XUCB30130000000100010001", name: "ИП Кравченко О. Н.", unp: "991000016" },
        created_at: "2026-10-28T11:02:00+03:00",
        fields: { from_account_id: "acc_byn_main", counterparty_id: "cp_kovalev", amount: "800.00", currency: "BYN", purpose: "Аренда помещения по договору № 12-А за октябрь 2026" },
        payee: KOVALEV,
        status_history: [
          { status: "DRAFT", at: "2026-10-28T11:02:00+03:00" },
          { status: "AWAITING_SIGNATURE", at: "2026-10-28T11:02:10+03:00" },
          { status: "SIGNED", at: "2026-10-28T11:03:00+03:00" },
          { status: "ACCEPTED", at: "2026-10-28T11:03:02+03:00" },
          { status: "EXECUTED", at: "2026-10-28T11:03:04+03:00" },
        ],
      },
      executed(55, "2026-10-24", "875.00", FSZN, "Взносы в ФСЗН за сентябрь 2026", "budget_payment"),
      executed(54, "2026-10-20", "45.00", SVYAZ, "Интернет и телефония за октябрь 2026"),
      executed(53, "2026-10-15", "250.00", BUH, "Бухгалтерское сопровождение за сентябрь 2026"),
      executed(52, "2026-09-28", "800.00", KOVALEV, "Аренда помещения по договору № 12-А за сентябрь 2026"),
      executed(51, "2026-09-18", "2400.00", BELMEBEL, "Оплата по счёту № 391 от 12.09.2026 за фурнитуру"),
    ],
    counterparties: [BELMEBEL, KOVALEV],
    phone: [],
    obligations: [
      { id: "obl_fszn", kind: "fszn", title: "Взносы в ФСЗН за работников за октябрь 2026", amount: "875.00", currency: "BYN", due_date: "2026-11-25", recipient_id: "cp_fszn", status: "upcoming" },
      { id: "obl_tax", kind: "tax", title: "Подоходный налог ИП за IV квартал 2026", amount: "1480.00", currency: "BYN", due_date: "2027-01-22", recipient_id: "cp_imns", status: "upcoming" },
    ],
    invoices: [
      { id: "inv_418", direction: "incoming", number: "418", issued_at: "2026-11-20", due_date: "2026-11-30", counterparty_id: "cp_belmebel", amount: "1250.00", currency: "BYN", description: "Мебельная фурнитура", status: "unpaid" },
    ],
  };
}

function second(): Dataset {
  return {
    client: {
      id: "cl_second",
      name: "Индивидуальный предприниматель Мельник Денис Андреевич",
      short_name: "ИП Мельник Д. А.",
      unp: "991000044",
    },
    accounts: [
      {
        id: "acc_byn_second", iban: "BY12XUCB30130000000900020001", currency: "BYN", kind: "current",
        title: "Расчётный счёт", status: "active", is_default: true,
        balance: { account_id: "acc_byn_second", currency: "BYN", balance: "512.75", available: "512.75", blocked: "0.00", as_of: AS_OF },
      },
    ],
    transactions: [
      { id: "tr_s1", account_id: "acc_byn_second", booked_at: "2026-11-20", direction: "credit", amount: "600.00", currency: "BYN", counterparty_name: "ООО «Мастерская света»", purpose: "Оплата по договору № 4 от 02.11.2026" },
    ],
    documents: [],
    counterparties: [],
    phone: [],
  };
}

/** Свежая копия данных: у каждого запуска заглушки — своё состояние. */
export function freshData(): Record<DemoProfile, Dataset> {
  return { main: main(), second: second() };
}

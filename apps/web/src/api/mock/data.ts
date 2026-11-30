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
    // один реестр операций за полгода: из него считаются и выписка, и категории, и месяцы, и ответ помощника —
    // цифры на разных экранах сходятся (проверка вида v6, правка 1)
    transactions: [
      { id: "tr_6", account_id: "acc_byn_main", booked_at: "2026-11-24", direction: "debit", amount: "45.00", currency: "BYN", counterparty_name: "Банк Вежа", purpose: "Комиссия за обслуживание счёта за ноябрь 2026", spending: "fees", category: "bank_fee" },
      { id: "tr_5", account_id: "acc_byn_main", booked_at: "2026-11-24", direction: "credit", amount: "1240.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами", spending: "income", category: "acquiring", spending_reason: "rule:incoming" },
      { id: "tr_4", account_id: "acc_byn_main", booked_at: "2026-11-21", direction: "credit", amount: "2300.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 112 от 14.11.2026", spending: "income", category: "customer", spending_reason: "rule:incoming" },
      { id: "trc_1", account_id: "acc_byn_main", booked_at: "2026-11-20", direction: "debit", amount: "64.20", currency: "BYN", counterparty_name: "Магазин «Корзинка»", purpose: "Оплата картой •• 4821", spending: "groceries", category: "other", mcc: "5411", spending_reason: "mcc:5411" },
      { id: "trc_2", account_id: "acc_byn_main", booked_at: "2026-11-18", direction: "debit", amount: "118.40", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой •• 4821", spending: "fuel", category: "other", mcc: "5541", spending_reason: "mcc:5541" },
      { id: "trl_2", account_id: "acc_byn_main", booked_at: "2026-11-15", direction: "debit", amount: "312.00", currency: "BYN", counterparty_name: "Банк Вежа", purpose: "Платёж по кредиту, договор № КР-118/25", spending: "credit", category: "loan" },
      { id: "trc_3", account_id: "acc_byn_main", booked_at: "2026-11-12", direction: "debit", amount: "27.50", currency: "BYN", counterparty_name: "Кофейня «Зерно»", purpose: "Оплата картой •• 4821", spending: "cafe", category: "other", mcc: "5814", spending_reason: "mcc:5814" },
      { id: "tr_3", account_id: "acc_byn_main", booked_at: "2026-10-28", direction: "debit", amount: "800.00", currency: "BYN", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за октябрь 2026", spending: "rent", category: "rent", document_id: "doc_56" },
      { id: "tr_o4", account_id: "acc_byn_main", booked_at: "2026-10-24", direction: "debit", amount: "875.00", currency: "BYN", counterparty_name: "Отдел ФСЗН Ленинского района", purpose: "Взносы в ФСЗН за сентябрь 2026", spending: "taxes", category: "fszn", document_id: "doc_55" },
      { id: "tr_o3", account_id: "acc_byn_main", booked_at: "2026-10-22", direction: "credit", amount: "1720.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами", spending: "income", category: "acquiring", spending_reason: "rule:incoming" },
      { id: "tr_o2", account_id: "acc_byn_main", booked_at: "2026-10-20", direction: "debit", amount: "45.00", currency: "BYN", counterparty_name: "ООО «Связь-Онлайн»", purpose: "Интернет и телефония за октябрь 2026", spending: "telecom", category: "other", document_id: "doc_54" },
      { id: "trl_1", account_id: "acc_byn_main", booked_at: "2026-10-15", direction: "debit", amount: "312.00", currency: "BYN", counterparty_name: "Банк Вежа", purpose: "Платёж по кредиту, договор № КР-118/25", spending: "credit", category: "loan" },
      { id: "tr_o1", account_id: "acc_byn_main", booked_at: "2026-10-15", direction: "debit", amount: "250.00", currency: "BYN", counterparty_name: "ООО «Бухгалтер-Профи»", purpose: "Бухгалтерское сопровождение за сентябрь 2026", spending: "other", category: "other", document_id: "doc_53" },
      { id: "trc_4", account_id: "acc_byn_main", booked_at: "2026-10-10", direction: "debit", amount: "412.00", currency: "BYN", counterparty_name: "Авиакасса «Крыло»", purpose: "Оплата картой •• 4821", spending: "travel", category: "other", mcc: "4511", spending_reason: "mcc:4511" },
      { id: "trc_5", account_id: "acc_byn_main", booked_at: "2026-10-10", direction: "credit", amount: "2400.00", currency: "BYN", counterparty_name: "ООО «Эволюшн Интерьер»", purpose: "Оплата по договору. Evolution Interior", spending: "income", category: "customer", spending_reason: "rule:incoming" },
      { id: "trc_o", account_id: "acc_byn_main", booked_at: "2026-10-08", direction: "debit", amount: "121.30", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой •• 4821", spending: "fuel", category: "other", mcc: "5541", spending_reason: "mcc:5541" },
      { id: "tr_s3", account_id: "acc_byn_main", booked_at: "2026-09-28", direction: "debit", amount: "800.00", currency: "BYN", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за сентябрь 2026", spending: "rent", category: "rent", document_id: "doc_52" },
      { id: "tr_s4", account_id: "acc_byn_main", booked_at: "2026-09-25", direction: "credit", amount: "3100.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 98 от 18.09.2026", spending: "income", category: "customer", spending_reason: "rule:incoming" },
      { id: "tr_s2", account_id: "acc_byn_main", booked_at: "2026-09-18", direction: "debit", amount: "2400.00", currency: "BYN", counterparty_name: "ООО «Белмебельторг»", purpose: "Оплата по счёту № 391 от 12.09.2026 за фурнитуру", spending: "suppliers", category: "supplier", document_id: "doc_51" },
      { id: "tr_s1", account_id: "acc_byn_main", booked_at: "2026-09-15", direction: "debit", amount: "875.00", currency: "BYN", counterparty_name: "Отдел ФСЗН Ленинского района", purpose: "Взносы в ФСЗН за август 2026", spending: "taxes", category: "fszn" },
      { id: "tr_s5", account_id: "acc_byn_main", booked_at: "2026-09-11", direction: "credit", amount: "2140.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами", spending: "income", category: "acquiring", spending_reason: "rule:incoming" },
      { id: "trc_s", account_id: "acc_byn_main", booked_at: "2026-09-09", direction: "debit", amount: "98.60", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой •• 4821", spending: "fuel", category: "other", mcc: "5541", spending_reason: "mcc:5541" },
      { id: "tr_a3", account_id: "acc_byn_main", booked_at: "2026-08-28", direction: "debit", amount: "800.00", currency: "BYN", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за август 2026", spending: "rent", category: "rent" },
      { id: "tr_a2", account_id: "acc_byn_main", booked_at: "2026-08-25", direction: "debit", amount: "875.00", currency: "BYN", counterparty_name: "Отдел ФСЗН Ленинского района", purpose: "Взносы в ФСЗН за июль 2026", spending: "taxes", category: "fszn" },
      { id: "tr_a4", account_id: "acc_byn_main", booked_at: "2026-08-21", direction: "credit", amount: "2960.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 84 от 14.08.2026", spending: "income", category: "customer", spending_reason: "rule:incoming" },
      { id: "trc_a", account_id: "acc_byn_main", booked_at: "2026-08-19", direction: "debit", amount: "31.40", currency: "BYN", counterparty_name: "Кофейня «Зерно»", purpose: "Оплата картой •• 4821", spending: "cafe", category: "other", mcc: "5814", spending_reason: "mcc:5814" },
      { id: "tr_a1", account_id: "acc_byn_main", booked_at: "2026-08-13", direction: "debit", amount: "1060.00", currency: "BYN", counterparty_name: "ООО «Белмебельторг»", purpose: "Оплата по счёту № 356 от 07.08.2026 за фурнитуру", spending: "suppliers", category: "supplier" },
      { id: "tr_a5", account_id: "acc_byn_main", booked_at: "2026-08-07", direction: "credit", amount: "1500.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами", spending: "income", category: "acquiring", spending_reason: "rule:incoming" },
      { id: "trc_a2", account_id: "acc_byn_main", booked_at: "2026-08-06", direction: "debit", amount: "112.80", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой •• 4821", spending: "fuel", category: "other", mcc: "5541", spending_reason: "mcc:5541" },
      { id: "tr_l3", account_id: "acc_byn_main", booked_at: "2026-07-28", direction: "debit", amount: "800.00", currency: "BYN", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за июль 2026", spending: "rent", category: "rent" },
      { id: "tr_l2", account_id: "acc_byn_main", booked_at: "2026-07-24", direction: "debit", amount: "875.00", currency: "BYN", counterparty_name: "Отдел ФСЗН Ленинского района", purpose: "Взносы в ФСЗН за июнь 2026", spending: "taxes", category: "fszn" },
      { id: "tr_l4", account_id: "acc_byn_main", booked_at: "2026-07-23", direction: "credit", amount: "3380.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 71 от 16.07.2026", spending: "income", category: "customer", spending_reason: "rule:incoming" },
      { id: "trc_l", account_id: "acc_byn_main", booked_at: "2026-07-17", direction: "debit", amount: "104.50", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой •• 4821", spending: "fuel", category: "other", mcc: "5541", spending_reason: "mcc:5541" },
      { id: "tr_l1", account_id: "acc_byn_main", booked_at: "2026-07-14", direction: "debit", amount: "1380.00", currency: "BYN", counterparty_name: "ООО «Белмебельторг»", purpose: "Оплата по счёту № 322 от 08.07.2026 за фурнитуру", spending: "suppliers", category: "supplier" },
      { id: "tr_l5", account_id: "acc_byn_main", booked_at: "2026-07-09", direction: "credit", amount: "1500.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами", spending: "income", category: "acquiring", spending_reason: "rule:incoming" },
      { id: "tr_j3", account_id: "acc_byn_main", booked_at: "2026-06-26", direction: "debit", amount: "800.00", currency: "BYN", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за июнь 2026", spending: "rent", category: "rent" },
      { id: "tr_j2", account_id: "acc_byn_main", booked_at: "2026-06-24", direction: "debit", amount: "875.00", currency: "BYN", counterparty_name: "Отдел ФСЗН Ленинского района", purpose: "Взносы в ФСЗН за май 2026", spending: "taxes", category: "fszn" },
      { id: "tr_j4", account_id: "acc_byn_main", booked_at: "2026-06-19", direction: "credit", amount: "2350.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 60 от 12.06.2026", spending: "income", category: "customer", spending_reason: "rule:incoming" },
      { id: "trc_j", account_id: "acc_byn_main", booked_at: "2026-06-18", direction: "debit", amount: "96.00", currency: "BYN", counterparty_name: "АЗС «Белтопливо»", purpose: "Оплата картой •• 4821", spending: "fuel", category: "other", mcc: "5541", spending_reason: "mcc:5541" },
      { id: "tr_j1", account_id: "acc_byn_main", booked_at: "2026-06-12", direction: "debit", amount: "1150.00", currency: "BYN", counterparty_name: "ООО «Белмебельторг»", purpose: "Оплата по счёту № 287 от 05.06.2026 за фурнитуру", spending: "suppliers", category: "supplier" },
      { id: "tr_j5", account_id: "acc_byn_main", booked_at: "2026-06-05", direction: "credit", amount: "1900.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с картами", spending: "income", category: "acquiring", spending_reason: "rule:incoming" },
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

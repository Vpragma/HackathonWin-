// Заглушка банка по контракту apps/common: интерфейс работает на ней, пока нет apps/mockbank.
// Все люди, компании, УНП и счета вымышлены; код банка XUCB несуществующий.
import type { BankApi, DemoProfile } from "../bank";
import type { Account, Balance, ClientProfile, Document, LoginResult, Transaction } from "../../contracts/bank";
import { ApiError } from "../errors";

interface Dataset {
  client: ClientProfile;
  accounts: Account[];
  balances: Balance[];
  transactions: Transaction[];
  documents: Document[];
}

const AS_OF = "2026-11-25T10:00:00+03:00";

const MAIN: Dataset = {
  client: { id: "cl_main", name: "Индивидуальный предприниматель Кравченко Ольга Николаевна", short_name: "ИП Кравченко О. Н.", unp: "991000016" },
  accounts: [
    { id: "acc_byn_main", iban: "BY97XUCB30130000000100010001", currency: "BYN", kind: "current", title: "Расчётный счёт", status: "active", is_default: true },
    { id: "acc_usd", iban: "BY93XUCB30130000000100020840", currency: "USD", kind: "currency", title: "Валютный счёт", status: "active" },
  ],
  balances: [
    { account_id: "acc_byn_main", currency: "BYN", balance: "3870.40", available: "3870.40", blocked: "0.00", as_of: AS_OF },
    { account_id: "acc_usd", currency: "USD", balance: "1200.00", available: "1200.00", blocked: "0.00", as_of: AS_OF },
  ],
  transactions: [
    { id: "tr_6", account_id: "acc_byn_main", booked_at: "2026-11-24", direction: "debit", amount: "45.00", currency: "BYN", counterparty_name: "Учебный банк", purpose: "Комиссия за обслуживание счёта за ноябрь 2026" },
    { id: "tr_5", account_id: "acc_byn_main", booked_at: "2026-11-24", direction: "credit", amount: "1240.00", currency: "BYN", counterparty_name: "Эквайринг, терминал 0147", purpose: "Зачисление по операциям с карточками" },
    { id: "tr_4", account_id: "acc_byn_main", booked_at: "2026-11-21", direction: "credit", amount: "2300.00", currency: "BYN", counterparty_name: "ООО «Северный двор»", purpose: "Оплата по счёту № 112 от 14.11.2026" },
    { id: "tr_3", account_id: "acc_byn_main", booked_at: "2026-10-28", direction: "debit", amount: "800.00", currency: "BYN", counterparty_name: "ИП Ковалёв С. М.", purpose: "Аренда помещения по договору № 12-А за октябрь 2026", document_id: "doc_56" },
  ],
  documents: [
    {
      id: "doc_57", number: "57", type: "payment_order", title: "Платёжное поручение", status: "AWAITING_SIGNATURE",
      amount: "1250.00", currency: "BYN", fee: "1.20", fingerprint: "sha256:a1b2c3d4e5f6", created_via: "agent",
      created_at: "2026-11-25T09:58:00+03:00",
      payee: { id: "cp_belmebel", name: "ООО «Белмебельторг»", unp: "991000031", iban: "BY88XUCB30130000000300010001", bic: "XUCBBY2X", bank_name: "Учебный банк" },
      status_history: [{ status: "DRAFT", at: "2026-11-25T09:58:00+03:00" }, { status: "AWAITING_SIGNATURE", at: "2026-11-25T09:58:05+03:00" }],
    },
    {
      id: "doc_56", number: "56", type: "payment_order", title: "Платёжное поручение", status: "EXECUTED",
      amount: "800.00", currency: "BYN", fee: "0.00", fingerprint: "sha256:0f9e8d7c6b5a", created_via: "web",
      created_at: "2026-10-28T11:02:00+03:00",
      payee: { id: "cp_kovalev", name: "ИП Ковалёв С. М.", unp: "991000029", iban: "BY44XUCB30130000000200010001", bic: "XUCBBY2X", bank_name: "Учебный банк" },
      status_history: [
        { status: "DRAFT", at: "2026-10-28T11:02:00+03:00" },
        { status: "AWAITING_SIGNATURE", at: "2026-10-28T11:02:10+03:00" },
        { status: "SIGNED", at: "2026-10-28T11:03:00+03:00" },
        { status: "ACCEPTED", at: "2026-10-28T11:03:02+03:00" },
        { status: "EXECUTED", at: "2026-10-28T11:03:04+03:00" },
      ],
    },
  ],
};

const SECOND: Dataset = {
  client: { id: "cl_second", name: "Индивидуальный предприниматель Мельник Денис Андреевич", short_name: "ИП Мельник Д. А.", unp: "991000044" },
  accounts: [{ id: "acc_byn_second", iban: "BY12XUCB30130000000900020001", currency: "BYN", kind: "current", title: "Расчётный счёт", status: "active", is_default: true }],
  balances: [{ account_id: "acc_byn_second", currency: "BYN", balance: "512.75", available: "512.75", blocked: "0.00", as_of: AS_OF }],
  transactions: [
    { id: "tr_s1", account_id: "acc_byn_second", booked_at: "2026-11-20", direction: "credit", amount: "600.00", currency: "BYN", counterparty_name: "ООО «Мастерская света»", purpose: "Оплата по договору № 4 от 02.11.2026" },
  ],
  documents: [],
};

const DATA: Record<DemoProfile, Dataset> = { main: MAIN, second: SECOND };

function tokenFor(profile: DemoProfile, kind: "access" | "sign" | "phone"): string {
  return `mock-${kind}-${profile}`;
}

function datasetOf(token: string): Dataset {
  const m = /^mock-access-(main|second)$/.exec(token);
  if (!m) throw new ApiError(401, { code: "UNAUTHORIZED" as never, message: "Нет пропуска" });
  return DATA[m[1] as DemoProfile];
}

const notFound = () => new ApiError(404, { code: "NOT_FOUND", message: "Не найдено" });

export function createMockBankApi(): BankApi {
  return {
    async demoLogin(profile): Promise<LoginResult> {
      return {
        access_token: tokenFor(profile, "access"),
        sign_token: tokenFor(profile, "sign"),
        phone_token: tokenFor(profile, "phone"),
        client: DATA[profile].client,
        expires_at: "2026-11-25T18:00:00+03:00",
      };
    },
    async logout() {},
    async listAccounts(token) {
      return datasetOf(token).accounts;
    },
    async getBalance(token, accountId) {
      const b = datasetOf(token).balances.find((x) => x.account_id === accountId);
      if (!b) throw notFound();
      return b;
    },
    async listTransactions(token, accountId, limit = 20) {
      return datasetOf(token).transactions.filter((x) => x.account_id === accountId).slice(0, limit);
    },
    async listDocuments(token) {
      return datasetOf(token).documents;
    },
    async getDocument(token, documentId) {
      const d = datasetOf(token).documents.find((x) => x.id === documentId);
      if (!d) throw notFound();
      return d;
    },
  };
}

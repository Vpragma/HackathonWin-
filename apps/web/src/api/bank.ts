import type {
  Account,
  Balance,
  ClientProfile,
  Document,
  Invoice,
  LoginResult,
  Obligation,
  PhoneMessage,
  Transaction,
} from "../contracts/bank";
import type { Card } from "../contracts/bank_wave2";
import { parseCaps, parseOverdraft, type BankCapabilities, type Overdraft } from "../bankCaps";
import { config } from "../config";
import { ApiError } from "./errors";
import { itemsOf, requestJson, type Page } from "./http";

/** Логин готового учебного клиента: main, second и другие — список даёт банк (`loginOptions`). */
export type DemoProfile = string;

/** Что показать на экране входа (docs/21, раздел 1.1). */
export interface LoginOptions {
  public: boolean;
  guest: { open: boolean; left: number; closed?: boolean };
  password: boolean;
  clients: { login: string; name: string; about: string }[];
}

/**
 * Что интерфейс берёт у банка (apps/common/CONTRACTS.md, раздел 5). Пропуск передаётся явно в каждый вызов:
 * access_token — чтение и черновики, phone_token — только окно «телефон». sign_token сюда не попадает:
 * подпись идёт через модуль подтверждения помощника.
 */
export interface BankApi {
  demoLogin(profile: DemoProfile): Promise<LoginResult>;
  loginOptions(): Promise<LoginOptions>;
  /** Гость сайта; `profile` — кем войти на экране «Войти как»: своя копия данных этого готового клиента. */
  guestLogin(profile?: string): Promise<LoginResult>;
  passwordLogin(login: string, password: string): Promise<LoginResult>;
  logout(accessToken: string): Promise<void>;
  getClient(accessToken: string): Promise<ClientProfile>;
  listAccounts(accessToken: string): Promise<Account[]>;
  getBalance(accessToken: string, accountId: string): Promise<Balance>;
  listTransactions(accessToken: string, accountId: string, limit?: number): Promise<Transaction[]>;
  listDocuments(accessToken: string, limit?: number): Promise<Document[]>;
  /** Календарь обязательных платежей банка: суммы и сроки — данные банка, интерфейс их не считает. */
  listObligations(accessToken: string): Promise<Obligation[]>;
  /** Неоплаченные входящие счета со сроком не позже `dueBefore` (ГГГГ-ММ-ДД). */
  listUnpaidInvoices(accessToken: string, dueBefore?: string): Promise<Invoice[]>;
  getDocument(accessToken: string, documentId: string): Promise<Document>;
  /** Отмена черновика кнопкой человека — напрямую в банке (CONTRACTS.md, раздел 6). */
  cancelDocument(accessToken: string, documentId: string, idempotencyKey: string): Promise<Document>;
  phoneMessages(phoneToken: string, afterId?: string): Promise<PhoneMessage[]>;
  /** Бизнес-карты клиента: маскированный номер, статус, дневной лимит. Полного номера банк не отдаёт. */
  listCards(accessToken: string): Promise<Card[]>;
  /** Что банк умеет: продукты, комиссия, пределы, обязательные поля. Банк такого не отдаёт — null. */
  capabilities(accessToken: string): Promise<BankCapabilities | null>;
  /** Овердрафт к счёту; в банке его нет — null. */
  overdraft(accessToken: string): Promise<Overdraft | null>;
}

const enc = encodeURIComponent;

/** Все пути банка — здесь и только здесь. */
export const bankPaths = {
  demoLogin: "/auth/demo-login",
  loginOptions: "/auth/options",
  guestLogin: "/auth/guest-login",
  passwordLogin: "/auth/password-login",
  logout: "/auth/logout",
  client: "/client",
  accounts: "/accounts",
  balance: (id: string) => `/accounts/${enc(id)}/balance`,
  transactions: (id: string, limit: number) => `/accounts/${enc(id)}/transactions?limit=${limit}`,
  documents: (limit: number) => `/documents?limit=${limit}`,
  obligations: "/obligations",
  unpaidInvoices: (dueBefore?: string) => `/invoices?direction=incoming&status=unpaid${dueBefore ? `&due_before=${enc(dueBefore)}` : ""}`,
  document: (id: string) => `/documents/${enc(id)}`,
  cancel: (id: string) => `/documents/${enc(id)}/cancel`,
  phoneMessages: (after?: string) => (after ? `/phone/messages?after=${enc(after)}` : "/phone/messages"),
  cards: "/cards",
  capabilities: "/capabilities",
  overdraft: "/overdraft",
} as const;

/** Чего в банке нет, того нет: 404 — не ошибка, а ответ. */
async function orNull<T>(data: Promise<unknown>, parse: (v: unknown) => T | null): Promise<T | null> {
  try {
    return parse(await data);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export function createHttpBankApi(base: string = config.bankBase): BankApi {
  return {
    demoLogin: (profile) => requestJson<LoginResult>(base, bankPaths.demoLogin, { method: "POST", body: { profile } }),
    loginOptions: () => requestJson<LoginOptions>(base, bankPaths.loginOptions),
    guestLogin: (profile) => requestJson<LoginResult>(base, bankPaths.guestLogin, { method: "POST", body: profile ? { profile } : {} }),
    passwordLogin: (login, password) => requestJson<LoginResult>(base, bankPaths.passwordLogin, { method: "POST", body: { login, password } }),
    logout: (token) => requestJson<void>(base, bankPaths.logout, { method: "POST", token }),
    getClient: (token) => requestJson<ClientProfile>(base, bankPaths.client, { token }),
    listAccounts: async (token) => itemsOf(await requestJson<Page<Account>>(base, bankPaths.accounts, { token })),
    getBalance: (token, id) => requestJson<Balance>(base, bankPaths.balance(id), { token }),
    listTransactions: async (token, id, limit = 20) =>
      itemsOf(await requestJson<Page<Transaction>>(base, bankPaths.transactions(id, limit), { token })),
    listDocuments: async (token, limit = 20) =>
      itemsOf(await requestJson<Page<Document>>(base, bankPaths.documents(limit), { token })),
    listObligations: async (token) => itemsOf(await requestJson<Page<Obligation>>(base, bankPaths.obligations, { token })),
    listUnpaidInvoices: async (token, dueBefore) => itemsOf(await requestJson<Page<Invoice>>(base, bankPaths.unpaidInvoices(dueBefore), { token })),
    getDocument: (token, id) => requestJson<Document>(base, bankPaths.document(id), { token }),
    cancelDocument: (token, id, key) =>
      requestJson<Document>(base, bankPaths.cancel(id), { method: "POST", token, body: {}, idempotencyKey: key }),
    phoneMessages: async (phoneToken, after) =>
      itemsOf(await requestJson<Page<PhoneMessage>>(base, bankPaths.phoneMessages(after), { token: phoneToken })),
    listCards: async (token) => itemsOf(await requestJson<Page<Card>>(base, bankPaths.cards, { token })),
    capabilities: (token) => orNull(requestJson(base, bankPaths.capabilities, { token }), parseCaps),
    overdraft: (token) => orNull(requestJson(base, bankPaths.overdraft, { token }), parseOverdraft),
  };
}

export type { Account, Balance, Card, ClientProfile, Document, Invoice, LoginResult, Obligation, PhoneMessage, Transaction };

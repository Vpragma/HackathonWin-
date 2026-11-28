import type { Account, Balance, ClientProfile, Document, LoginResult, Transaction } from "../contracts/bank";
import { config } from "../config";
import { itemsOf, requestJson } from "./http";

export type DemoProfile = "main" | "second";

/** Что интерфейс берёт у банка. Пути — в одном месте: после заморозки контрактов меняются только они. */
export interface BankApi {
  demoLogin(profile: DemoProfile): Promise<LoginResult>;
  logout(token: string): Promise<void>;
  listAccounts(token: string): Promise<Account[]>;
  getBalance(token: string, accountId: string): Promise<Balance>;
  listTransactions(token: string, accountId: string, limit?: number): Promise<Transaction[]>;
  listDocuments(token: string): Promise<Document[]>;
  getDocument(token: string, documentId: string): Promise<Document>;
}

export const bankPaths = {
  demoLogin: "/auth/demo-login",
  logout: "/auth/logout",
  accounts: "/accounts",
  balance: (id: string) => `/accounts/${encodeURIComponent(id)}/balance`,
  transactions: (id: string, limit: number) => `/accounts/${encodeURIComponent(id)}/transactions?limit=${limit}`,
  documents: "/documents",
  document: (id: string) => `/documents/${encodeURIComponent(id)}`,
} as const;

export function createHttpBankApi(base: string = config.bankBase): BankApi {
  return {
    demoLogin: (profile) => requestJson<LoginResult>(base, bankPaths.demoLogin, { method: "POST", body: { profile } }),
    logout: (token) => requestJson<void>(base, bankPaths.logout, { method: "POST", token }),
    listAccounts: async (token) => itemsOf(await requestJson<Account[] | { items: Account[] }>(base, bankPaths.accounts, { token })),
    getBalance: (token, id) => requestJson<Balance>(base, bankPaths.balance(id), { token }),
    listTransactions: async (token, id, limit = 20) =>
      itemsOf(await requestJson<Transaction[] | { items: Transaction[] }>(base, bankPaths.transactions(id, limit), { token })),
    listDocuments: async (token) => itemsOf(await requestJson<Document[] | { items: Document[] }>(base, bankPaths.documents, { token })),
    getDocument: (token, id) => requestJson<Document>(base, bankPaths.document(id), { token }),
  };
}

export type { Account, Balance, ClientProfile, Document, LoginResult, Transaction };

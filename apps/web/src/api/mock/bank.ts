// Заглушка банка по контракту apps/common: интерфейс работает на ней, пока нет apps/mockbank.
// Права — как у банка: access_token читает, phone_token читает только «телефон», чужое — NOT_FOUND.
import type { BankApi, DemoProfile } from "../bank";
import type { LoginResult } from "../../contracts/bank";
import { ApiError } from "../errors";
import { freshData, type Dataset } from "./data";

export type TokenKind = "access" | "sign" | "phone";

export class MockBankState {
  readonly data: Record<DemoProfile, Dataset> = freshData();

  token(profile: DemoProfile, kind: TokenKind): string {
    return `mock-${kind}-${profile}`;
  }

  /** Чей пропуск и какого вида; не тот вид — ACCESS_DENIED, как у банка. */
  owner(token: string | null | undefined, allowed: TokenKind[]): Dataset {
    const m = /^mock-(access|sign|phone)-(main|second)$/.exec(token ?? "");
    if (!m) throw new ApiError(403, { code: "ACCESS_DENIED", message: "Нет пропуска" });
    if (!allowed.includes(m[1] as TokenKind)) throw new ApiError(403, { code: "ACCESS_DENIED", message: "Пропуск не для этого действия" });
    return this.data[m[2] as DemoProfile];
  }
}

export const notFound = () => new ApiError(404, { code: "NOT_FOUND", message: "Не найдено" });

export function createMockBankApi(state = new MockBankState()): BankApi {
  return {
    async demoLogin(profile): Promise<LoginResult> {
      return {
        access_token: state.token(profile, "access"),
        sign_token: state.token(profile, "sign"),
        phone_token: state.token(profile, "phone"),
        client: state.data[profile].client,
        expires_at: "2026-11-25T18:00:00+03:00",
      };
    },
    async logout() {},
    async getClient(token) {
      return state.owner(token, ["access"]).client;
    },
    async listAccounts(token) {
      return state.owner(token, ["access"]).accounts;
    },
    async getBalance(token, accountId) {
      const b = state.owner(token, ["access"]).accounts.find((a) => a.id === accountId)?.balance;
      if (!b) throw notFound();
      return b;
    },
    async listTransactions(token, accountId, limit = 20) {
      return state.owner(token, ["access"]).transactions.filter((x) => x.account_id === accountId).slice(0, limit);
    },
    async listDocuments(token, limit = 20) {
      return [...state.owner(token, ["access", "sign"]).documents]
        .sort((a, b) => b.created_at.localeCompare(a.created_at))
        .slice(0, limit);
    },
    async getDocument(token, documentId) {
      const d = state.owner(token, ["access", "sign"]).documents.find((x) => x.id === documentId);
      if (!d) throw notFound();
      return structuredClone(d);
    },
    async phoneMessages(phoneToken, after) {
      const all = state.owner(phoneToken, ["phone"]).phone;
      const from = after ? all.findIndex((m) => m.id === after) + 1 : 0;
      return all.slice(from);
    },
  };
}

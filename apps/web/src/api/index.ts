import { config } from "../config";
import { createHttpBankApi, type BankApi } from "./bank";
import { createMockBankApi, MockBankState } from "./mock/bank";

export interface Api {
  bank: BankApi;
}

/** Заглушка или настоящие сервисы — по режиму сборки; адреса сервисов задаёт прокси. */
export function createApi(mode: "mock" | "http" = config.apiMode): Api {
  if (mode === "mock") {
    const state = new MockBankState();
    return { bank: createMockBankApi(state) };
  }
  return { bank: createHttpBankApi() };
}

export { ApiError } from "./errors";
export type { BankApi, DemoProfile } from "./bank";

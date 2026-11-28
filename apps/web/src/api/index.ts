import { config } from "../config";
import { createHttpBankApi, type BankApi } from "./bank";
import { createMockBankApi } from "./mock/bank";

export interface Api {
  bank: BankApi;
}

export function createApi(mode: "mock" | "http" = config.apiMode): Api {
  return { bank: mode === "mock" ? createMockBankApi() : createHttpBankApi() };
}

export { ApiError } from "./errors";
export type { BankApi, DemoProfile } from "./bank";

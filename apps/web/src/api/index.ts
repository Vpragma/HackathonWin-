import { config } from "../config";
import { createHttpAgentApi, type AgentApi } from "./agent";
import { createHttpBankApi, type BankApi } from "./bank";
import { createMockAgentApi } from "./mock/agent";
import { createMockBankApi, MockBankState } from "./mock/bank";
import { createMockMoneyApi } from "./mock/money";
import { createMockServiceApi } from "./mock/service";
import { createHttpMoneyApi, type MoneyApi } from "./money";
import { createHttpServiceApi, type ServiceApi } from "./service";

export interface Api {
  bank: BankApi;
  agent: AgentApi;
  /** Отчёты банка «Деньги под контролем»: выписка с отбором, аналитика, карты, кредит. */
  money: MoneyApi;
  /** Пульт сбоев демо: служебные точки банка через прокси (Р-37). */
  service: ServiceApi;
  /** Только у заглушки: её состояние — для тестов. */
  mock?: MockBankState;
}

/** Заглушка или настоящие сервисы — по режиму сборки; адреса сервисов задаёт прокси. */
export function createApi(mode: "mock" | "http" = config.apiMode): Api {
  if (mode === "mock") {
    const state = new MockBankState();
    return { bank: createMockBankApi(state), agent: createMockAgentApi(state), money: createMockMoneyApi(state), service: createMockServiceApi(state), mock: state };
  }
  return { bank: createHttpBankApi(), agent: createHttpAgentApi(), money: createHttpMoneyApi(), service: createHttpServiceApi() };
}

export { ApiError } from "./errors";
export type { AgentApi, ChatStreamEvent } from "./agent";
export type { BankApi, DemoProfile } from "./bank";
export type { MoneyApi } from "./money";

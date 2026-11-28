import { config } from "../config";
import { createHttpAgentApi, type AgentApi } from "./agent";
import { createHttpBankApi, type BankApi } from "./bank";
import { createMockAgentApi } from "./mock/agent";
import { createMockBankApi, MockBankState } from "./mock/bank";
import { createMockServiceApi } from "./mock/service";
import { createHttpServiceApi, type ServiceApi } from "./service";

export interface Api {
  bank: BankApi;
  agent: AgentApi;
  /** Пульт сбоев демо: служебные точки банка через прокси (Р-37). */
  service: ServiceApi;
  /** Только у заглушки: её состояние — для тестов. */
  mock?: MockBankState;
}

/** Заглушка или настоящие сервисы — по режиму сборки; адреса сервисов задаёт прокси. */
export function createApi(mode: "mock" | "http" = config.apiMode): Api {
  if (mode === "mock") {
    const state = new MockBankState();
    return { bank: createMockBankApi(state), agent: createMockAgentApi(state), service: createMockServiceApi(state), mock: state };
  }
  return { bank: createHttpBankApi(), agent: createHttpAgentApi(), service: createHttpServiceApi() };
}

export { ApiError } from "./errors";
export type { AgentApi, ChatStreamEvent } from "./agent";
export type { BankApi, DemoProfile } from "./bank";

import { currentBank } from "../bankChoice";
import { config } from "../config";
import { createHttpAgentApi, type AgentApi } from "./agent";
import { createHttpBankApi, type BankApi } from "./bank";
import { createMockAgentApi } from "./mock/agent";
import { createMockBankApi, MockBankState } from "./mock/bank";
import { createMockMoneyApi } from "./mock/money";
import { createMockMoneyApiB } from "./mock/moneyB";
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

/** У заглушки два банка: каждый вызов идёт в тот, куда вошёл человек (у сервисов это делает адрес). */
function byBank<T extends object>(a: T, b: T): T {
  return new Proxy(a, { get: (target, prop) => Reflect.get(currentBank() === "b" ? b : target, prop) });
}

/** Заглушка или настоящие сервисы — по режиму сборки; адреса сервисов задаёт прокси. */
export function createApi(mode: "mock" | "http" = config.apiMode): Api {
  if (mode === "mock") {
    const a = new MockBankState();
    const b = new MockBankState("b");
    return {
      bank: byBank(createMockBankApi(a), createMockBankApi(b)),
      agent: byBank(createMockAgentApi(a), createMockAgentApi(b)),
      money: byBank(createMockMoneyApi(a), createMockMoneyApiB(b)),
      service: byBank(createMockServiceApi(a), createMockServiceApi(b)),
      mock: a,
    };
  }
  return { bank: createHttpBankApi(), agent: createHttpAgentApi(), money: createHttpMoneyApi(), service: createHttpServiceApi() };
}

export { ApiError } from "./errors";
export type { AgentApi, ChatStreamEvent } from "./agent";
export type { BankApi, DemoProfile } from "./bank";
export type { MoneyApi } from "./money";

// Пульт сбоев демо (BACKLOG 2.4, work/DESIGN.md 6.13): служебные точки банка /_service/*. Ключ интерфейс
// не знает и не шлёт: его подставляет прокси при HW_DEMO_CONSOLE=1 (Р-37). Пульт закрыт — банк отвечает 404,
// и кнопки пульта в шапке нет вовсе.
import { ApiError } from "./errors";
import { requestJson } from "./http";

export interface Fault {
  id: string;
  type: string;
  mode: "once" | "always";
  at: string;
  operation?: string | null;
  client?: "main" | "second" | null;
  params?: Record<string, unknown>;
  fired?: number;
}

export interface FaultsState {
  items: Fault[];
  /** Тип → где может сработать (первое — по умолчанию). */
  types: Record<string, string[]>;
}

export interface ServiceState {
  on_hold: { id: string; number: string; amount: string }[];
  awaiting_signature: { id: string; number: string; amount: string; client?: string }[];
}

export interface FaultInput {
  type: string;
  mode: "once" | "always";
  at?: string;
  client?: "main" | "second" | null;
  params?: Record<string, unknown>;
}

/** Выключатель помощника (BACKLOG 2.18): целиком или для отдельных клиентов. */
export interface AssistantState {
  enabled: boolean;
  disabled_clients: string[];
}

export interface ServiceApi {
  /** null — выключатель закрыт (нет пульта): блока в панели нет. */
  assistant(): Promise<AssistantState | null>;
  setAssistant(enabled: boolean): Promise<AssistantState>;
  /** null — пульт закрыт у банка (404): кнопки нет. */
  faults(): Promise<FaultsState | null>;
  state(): Promise<ServiceState>;
  addFault(input: FaultInput): Promise<Fault>;
  removeFault(id: string): Promise<void>;
  clearFaults(): Promise<void>;
  tamper(documentId: string, change: { amount?: string; payee_iban?: string }): Promise<void>;
  hold(documentId: string, action: "release" | "reject"): Promise<void>;
  reset(): Promise<void>;
  /** Журнал помощника в обход сервиса (docs/15, 3.5): «Подправить запись задним числом», «Удалить запись». */
  tamperJournal(action: "edit" | "delete"): Promise<{ seq: number | null }>;
  /** «Вернуть как было». */
  restoreJournal(): Promise<void>;
}

const BASE = "/bank/api";
const AGENT_BASE = "/agent/api";
const enc = encodeURIComponent;

export function createHttpServiceApi(base: string = BASE, agentBase: string = AGENT_BASE): ServiceApi {
  return {
    async assistant() {
      try {
        return await requestJson<AssistantState>(agentBase, "/_service/assistant");
      } catch (err) {
        if (err instanceof ApiError && (err.status === 404 || err.status === 403)) return null;
        throw err;
      }
    },
    setAssistant: (enabled) => requestJson<AssistantState>(agentBase, "/_service/assistant", { method: "POST", body: { enabled } }),
    async faults() {
      try {
        return await requestJson<FaultsState>(base, "/_service/faults");
      } catch (err) {
        if (err instanceof ApiError && (err.status === 404 || err.status === 403)) return null;
        throw err;
      }
    },
    state: () => requestJson<ServiceState>(base, "/_service/state"),
    addFault: (input) => requestJson<Fault>(base, "/_service/faults", { method: "POST", body: input }),
    removeFault: (id) => requestJson<void>(base, `/_service/faults/${enc(id)}`, { method: "DELETE" }),
    clearFaults: () => requestJson<void>(base, "/_service/faults", { method: "DELETE" }),
    tamper: (id, change) => requestJson<void>(base, `/_service/documents/${enc(id)}/tamper`, { method: "POST", body: change }),
    hold: (id, action) => requestJson<void>(base, `/_service/documents/${enc(id)}/hold`, { method: "POST", body: { action } }),
    reset: () => requestJson<void>(base, "/_service/reset", { method: "POST", body: {} }),
    tamperJournal: (action) => requestJson<{ seq: number | null }>(agentBase, "/_service/journal/tamper", { method: "POST", body: { action } }),
    restoreJournal: () => requestJson<void>(agentBase, "/_service/journal/restore", { method: "POST", body: {} }),
  };
}

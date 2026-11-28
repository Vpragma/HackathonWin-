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

export interface ServiceApi {
  /** null — пульт закрыт у банка (404): кнопки нет. */
  faults(): Promise<FaultsState | null>;
  state(): Promise<ServiceState>;
  addFault(input: FaultInput): Promise<Fault>;
  removeFault(id: string): Promise<void>;
  clearFaults(): Promise<void>;
  tamper(documentId: string, change: { amount?: string; payee_iban?: string }): Promise<void>;
  hold(documentId: string, action: "release" | "reject"): Promise<void>;
  reset(): Promise<void>;
}

const BASE = "/bank/api";
const enc = encodeURIComponent;

export function createHttpServiceApi(base: string = BASE): ServiceApi {
  return {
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
  };
}

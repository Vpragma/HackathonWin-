// Запросы пульта банка. Пропуск сотрудника — свой, живёт только в этой вкладке и уходит в заголовке Authorization;
// клиентский пропуск сюда не попадает, и наоборот.
import { config } from "../config";
import { ApiError } from "../api/errors";
import { requestJson, type RequestOptions } from "../api/http";
import type {
  Change,
  ClientsData,
  ExamData,
  Handoff,
  HandoffFull,
  Header,
  JournalFilters,
  JournalPage,
  LoginData,
  ModelData,
  OperationsData,
  Overview,
  Person,
  RatingsData,
  RulesData,
  SecurityData,
  StandData,
  TextsData,
  Turn,
  Verify,
} from "./types";

const KEY = "hw.staff.v1";
const BASE = `${config.agentBase}/admin`;

/** Вход гостей сайта по ссылке (docs/21): открыт ли, сколько гостей сейчас, сколько вышло при закрытии. */
export interface GuestEntry {
  open: boolean;
  count: number;
  limit: number;
  out?: number;
}

export type Call = <T>(path: string, opts?: RequestOptions) => Promise<T>;

export function savedToken(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function saveToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(KEY, token);
    else sessionStorage.removeItem(KEY);
  } catch {
    // хранилища нет — пропуск живёт до перезагрузки страницы
  }
}

export interface AdminApi {
  staff(): Promise<{ items: Person[]; bank_name: string; password?: boolean }>;
  login(staffId: string, password?: string): Promise<LoginData>;
  logout(): Promise<unknown>;
  header(): Promise<Header>;
  overview(): Promise<Overview>;
  turns(query: Record<string, string>): Promise<JournalPage>;
  filters(): Promise<JournalFilters>;
  turn(id: string): Promise<Turn>;
  reveal(id: string): Promise<{ question: string; answer: string }>;
  handoffs(): Promise<{ items: Handoff[] }>;
  handoff(id: string): Promise<HandoffFull>;
  take(id: string): Promise<HandoffFull>;
  reply(id: string, text: string): Promise<HandoffFull>;
  giveBack(id: string): Promise<HandoffFull>;
  revealAsk(id: string): Promise<HandoffFull>;
  ratings(value: string, guests: boolean): Promise<RatingsData>;
  guestTalks(): Promise<Blob>;
  decideRating(id: string, status: string): Promise<unknown>;
  clearRatings(): Promise<{ cleared: number }>;
  change(key: string, value: unknown): Promise<{ change: Change; applied: boolean; header: Header }>;
  decide(id: string, accept: boolean): Promise<{ change: Change; header: Header }>;
  /** История изменений раздела: кто, когда, что было и что стало. */
  changes(section: string): Promise<{ items: Change[] }>;
  operations(): Promise<OperationsData>;
  rules(): Promise<RulesData>;
  model(): Promise<ModelData>;
  exam(): Promise<ExamData>;
  examStart(kind: string, model: string): Promise<unknown>;
  examStop(): Promise<unknown>;
  security(): Promise<SecurityData>;
  verify(): Promise<Verify>;
  addAttack(text: string, kind: string, traceId: string | null): Promise<unknown>;
  tamper(action: string): Promise<unknown>;
  clients(): Promise<ClientsData>;
  /** Вход гостей сайта: открыт ли; дома его нет (404). */
  guestEntry(): Promise<GuestEntry>;
  setGuestEntry(open: boolean): Promise<GuestEntry>;
  /** «Сбросить лимит»: суточный счётчик сообщений посетителей сайта — с нуля (запись 02.12 11:45). */
  resetGuestLimit(): Promise<{ reset: number; limit: number }>;
  switchClient(id: string, enabled: boolean): Promise<unknown>;
  unlink(id: string): Promise<{ unlinked: number }>;
  texts(): Promise<TextsData>;
  preview(text: string): Promise<{ text: string }>;
  setText(key: string, text: string | null): Promise<unknown>;
  stand(): Promise<StandData>;
  standCode(): Promise<unknown>;
  standReset(): Promise<unknown>;
  standLimits(body: Record<string, number>): Promise<unknown>;
  addFault(type: string, mode: string): Promise<unknown>;
  clearFaults(): Promise<unknown>;
  dataReset(): Promise<unknown>;
  report(name: string): Promise<Blob>;
}

/** Все запросы пульта поверх одной функции вызова: у демо-режима она своя (mock.ts). */
export function adminApi(call: Call, download: (path: string) => Promise<Blob>): AdminApi {
  const post = <T,>(path: string, body: unknown = {}) => call<T>(path, { method: "POST", body });
  const id = encodeURIComponent;
  return {
    staff: () => call("/staff"),
    login: (staffId, password) => post("/login", { staff_id: staffId, ...(password ? { password } : {}) }),
    logout: () => post("/logout"),
    header: () => call("/header"),
    overview: () => call("/overview"),
    turns: (query) => call(`/turns?${new URLSearchParams(query).toString()}`),
    filters: () => call("/journal/filters"),
    turn: (x) => call(`/turns/${id(x)}`),
    reveal: (x) => post(`/turns/${id(x)}/reveal`),
    handoffs: () => call("/handoffs"),
    handoff: (x) => call(`/handoffs/${id(x)}`),
    take: (x) => post(`/handoffs/${id(x)}/take`),
    reply: (x, text) => post(`/handoffs/${id(x)}/messages`, { text }),
    giveBack: (x) => post(`/handoffs/${id(x)}/return`),
    revealAsk: (x) => post(`/handoffs/${id(x)}/reveal-ask`),
    ratings: (value, guests) => call(`/ratings?value=${value}&guests=${guests}`),
    guestTalks: () => download("/guests/export"),
    decideRating: (x, status) => post(`/ratings/${id(x)}`, { status }),
    clearRatings: () => post("/ratings/clear", {}),
    change: (key, value) => post("/changes", { key, value }),
    decide: (x, accept) => post(`/changes/${id(x)}/decide`, { accept }),
    changes: (section) => call(`/changes?section=${id(section)}`),
    operations: () => call("/operations"),
    rules: () => call("/rules"),
    model: () => call("/model"),
    exam: () => call("/exam"),
    examStart: (kind, model) => post("/exam", { kind, model }),
    examStop: () => call("/exam", { method: "DELETE" }),
    security: () => call("/security"),
    verify: () => post("/security/verify"),
    addAttack: (text, kind, traceId) => post("/security/attacks", { text, kind, trace_id: traceId }),
    tamper: (action) => post("/security/tamper", { action }),
    clients: () => call("/clients"),
    guestEntry: () => call("/guests/entry"),
    setGuestEntry: (open) => post("/guests/entry", { open }),
    resetGuestLimit: () => post("/guests/limit/reset", {}),
    switchClient: (x, enabled) => post(`/clients/${id(x)}/assistant`, { enabled }),
    unlink: (x) => post(`/clients/${id(x)}/unlink`),
    texts: () => call("/texts"),
    preview: (text) => post("/texts/preview", { key: "preview", text }),
    setText: (key, text) => post("/texts", { key, text }),
    stand: () => call("/stand"),
    standCode: () => post("/stand/code"),
    standReset: () => post("/stand/reset"),
    standLimits: (body) => post("/stand/limits", body),
    addFault: (type, mode) => post("/stand/faults", { type, mode }),
    clearFaults: () => call("/stand/faults", { method: "DELETE" }),
    dataReset: () => post("/stand/data-reset"),
    report: (name) => download(`/reports/${id(name)}`),
  };
}

export function httpAdminApi(token: () => string | null): AdminApi {
  const call: Call = (path, opts = {}) => requestJson(BASE, path, { ...opts, token: token() });
  const download = async (path: string) => {
    const res = await fetch(`${BASE}${path}`, { headers: { Authorization: `Bearer ${token() ?? ""}` }, credentials: "same-origin" });
    if (!res.ok) throw new ApiError(res.status, null, res.statusText);
    return res.blob();
  };
  return adminApi(call, download);
}

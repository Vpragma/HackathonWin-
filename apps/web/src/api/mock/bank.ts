// Заглушка банка по контракту apps/common: интерфейс работает на ней, пока нет apps/mockbank.
// Права — как у банка: access_token читает и ведёт черновики, sign_token — подпись и чтение документа,
// phone_token — только «телефон». Чужое — NOT_FOUND, не тот пропуск — ACCESS_DENIED.
import type { HandoffState, HumanNews } from "../agent";
import type { BankApi, DemoProfile } from "../bank";
import type { AgentResponse, DocumentChecks, TurnRecord } from "../../contracts/agent_response";
import type { Document, LoginResult } from "../../contracts/bank";
import type { BankId } from "../../bankChoice";
import type { Wire } from "../../twobanks/types";
import { parseCaps, parseOverdraft } from "../../bankCaps";
import { ApiError } from "../errors";
import { CAPS, OVERDRAFT } from "./caps";
import { freshData, type Dataset } from "./data";
import { CARDS_B, freshDataB } from "./dataB";
import { fromKopecks, toKopecks } from "./kopecks";

export type TokenKind = "access" | "sign" | "phone";

export interface MockChallenge {
  id: string;
  documentId: string;
  fingerprint: string;
  code: string;
  expiresAt: number;
  attemptsLeft: number;
  used: boolean;
}

/** Через сколько миллисекунд после подписи документ «доезжает» до следующего статуса (как у банка — при чтении). */
const PROCESSING_STEP_MS = 1200;

export class MockBankState {
  /** Какой из двух учебных банков изображает заглушка. */
  readonly bank: BankId;
  data: Record<DemoProfile, Dataset>;
  readonly turns = new Map<string, { profile: DemoProfile; record: TurnRecord }>();
  readonly sessions = new Map<string, { profile: DemoProfile; traces: string[] }>();
  readonly checks = new Map<string, DocumentChecks>();
  readonly challenges = new Map<string, MockChallenge>();
  readonly idempotency = new Map<string, unknown>();
  readonly signedAt = new Map<string, number>();
  /** Запросы и ответы банка по ходу — для экрана «Два банка». */
  readonly wires = new Map<string, Wire>();
  /** Помощник отключён банком (выключатель пульта, BACKLOG 2.18). */
  assistantOff = false;
  /** Правка журнала на пульте сбоев (заглушка): проверка целостности её «находит». */
  journalTamper: "edit" | "delete" | null = null;
  /** Табло стенда в заглушке: 0 — учебные числа, -1 — после «Сбросить стенд», дальше — после «Выпустить новый код». */
  standRound = 0;
  /** Разговор с сотрудником банка в демо-режиме: очередь без сотрудника. */
  handoff: HandoffState = { status: "none", operator: "", messages: [] };
  /** Ответы сотрудника, которых клиент ещё не видел (заглушка: пусто, пока тест не положит). */
  humanNews: HumanNews = { items: [], unread: 0, open: false };
  /** Пауза между событиями потока помощника; в тестах — 0. */
  streamDelayMs = 150;
  private seq = 100;

  constructor(bank: BankId = "a") {
    this.bank = bank;
    this.data = this.fresh();
  }

  /** Исходные данные этого банка — при запуске и после сброса. */
  fresh(): Record<DemoProfile, Dataset> {
    return this.bank === "b" ? freshDataB() : freshData();
  }

  now(): number {
    return Date.now();
  }

  nextId(prefix: string): string {
    this.seq += 1;
    return `${prefix}_${this.seq}`;
  }

  iso(ms = this.now()): string {
    // Время по Минску, как у банка: смещение +03:00.
    const d = new Date(ms + 3 * 3600_000);
    return `${d.toISOString().slice(0, 19)}+03:00`;
  }

  token(profile: DemoProfile, kind: TokenKind): string {
    return `mock-${kind}-${profile}`;
  }

  profileOf(token: string | null | undefined, allowed: TokenKind[]): DemoProfile {
    const m = /^mock-(access|sign|phone)-(main|second)$/.exec(token ?? "");
    if (!m) throw new ApiError(403, { code: "ACCESS_DENIED", message: "Нет пропуска" });
    if (!allowed.includes(m[1] as TokenKind)) throw new ApiError(403, { code: "ACCESS_DENIED", message: "Пропуск не для этого действия" });
    return m[2] as DemoProfile;
  }

  owner(token: string | null | undefined, allowed: TokenKind[]): Dataset {
    return this.data[this.profileOf(token, allowed)];
  }

  document(token: string, documentId: string, allowed: TokenKind[]): Document {
    const doc = this.owner(token, allowed).documents.find((d) => d.id === documentId);
    if (!doc) throw notFound();
    this.advance(token, doc);
    this.holdClock(doc);
    return doc;
  }

  /** Пауза антимошенника: сколько ещё ждать — на момент чтения, как в apps/mockbank (fraud_seconds_left). */
  holdClock(doc: Document): void {
    const hold = doc.fraud_hold;
    if (!hold) return;
    const left = hold.release_at ? Math.max(0, Math.ceil((Date.parse(hold.release_at) - this.now()) / 1000)) : hold.pause_s;
    hold.seconds_left = left;
    hold.can_sign = Boolean(hold.acknowledged_at) && left === 0;
  }

  setStatus(doc: Document, status: Document["status"], at = this.iso()): void {
    doc.status = status;
    doc.updated_at = at;
    doc.status_history = [...(doc.status_history ?? []), { status, at }];
  }

  /** Подписанный документ проходит «принят банком» и «исполнен» по мере чтения — как в apps/mockbank. */
  private advance(token: string, doc: Document): void {
    const signed = this.signedAt.get(doc.id);
    if (signed === undefined) return;
    const elapsed = this.now() - signed;
    if (doc.status === "SIGNED" && elapsed >= PROCESSING_STEP_MS) this.setStatus(doc, "ACCEPTED", this.iso(signed + PROCESSING_STEP_MS));
    if (doc.status === "ACCEPTED" && elapsed >= 2 * PROCESSING_STEP_MS) {
      this.setStatus(doc, "EXECUTED", this.iso(signed + 2 * PROCESSING_STEP_MS));
      this.book(token, doc);
    }
  }

  /** Проводка исполненного платежа: строка выписки и новый остаток (копейки — как в банке). */
  private book(token: string, doc: Document): void {
    const data = this.owner(token, ["access", "sign"]);
    const account = data.accounts.find((a) => a.id === doc.payer?.account_id);
    if (!account?.balance || !doc.total_debit) return;
    const debit = toKopecks(doc.total_debit);
    account.balance = {
      ...account.balance,
      balance: fromKopecks(toKopecks(account.balance.balance) - debit),
      available: fromKopecks(toKopecks(account.balance.available) - debit),
      as_of: this.iso(),
    };
    // категория — как у прошлых платежей этому получателю: подписанная аренда не должна лечь в «Без категории»
    const before = data.transactions.find((x) => x.counterparty_name === doc.payee?.name && x.spending);
    data.transactions.unshift({
      id: this.nextId("tr"),
      account_id: account.id,
      booked_at: this.iso().slice(0, 10),
      direction: "debit",
      amount: doc.amount ?? doc.total_debit,
      currency: account.currency,
      counterparty_id: doc.payee?.id,
      counterparty_name: doc.payee?.name,
      purpose: doc.fields?.purpose,
      document_id: doc.id,
      ...(before ? { spending: before.spending, category: before.category } : {}),
    });
  }

  saveTurn(profile: DemoProfile, record: TurnRecord, response: AgentResponse | null): void {
    this.turns.set(record.trace_id, { profile, record: { ...record, response } });
    const session = this.sessions.get(response?.session_id ?? "") ?? { profile, traces: [] };
    if (response?.session_id) {
      if (!session.traces.includes(record.trace_id)) session.traces.push(record.trace_id);
      this.sessions.set(response.session_id, session);
    }
  }
}

export const notFound = () => new ApiError(404, { code: "NOT_FOUND", message: "Не найдено" });

/** Заглушка «вход гостей закрыт» (?closed=1) — для проверок вида. */
function mockGuestsClosed(): boolean {
  try {
    if (new URLSearchParams(window.location.search).has("closed")) sessionStorage.setItem("hw.mock.closed", "1");
    return sessionStorage.getItem("hw.mock.closed") === "1";
  } catch {
    return false;
  }
}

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
    async loginOptions() {
      return {
        public: true,
        guest: mockGuestsClosed() ? { open: false, left: 0, closed: true } : { open: true, left: 59 },
        password: true,
        clients: [
          { login: "main", name: state.data.main.client.short_name ?? state.data.main.client.name, about: "мебель на заказ" },
          { login: "second", name: state.data.second.client.short_name ?? state.data.second.client.name, about: "столярная мастерская" },
        ],
      };
    },
    async guestLogin(profile?: string) {
      const main = await this.demoLogin(profile === "second" ? "second" : "main");
      const name = profile ? (main.client.short_name ?? main.client.name) : "Гость 12";
      return { ...main, client: { ...main.client, id: "cl_guest12", short_name: name, name } };
    },
    async passwordLogin(login) {
      return this.demoLogin(login === "second" ? "second" : "main");
    },
    async logout() {},
    async getClient(token) {
      return state.owner(token, ["access"]).client;
    },
    async listAccounts(token) {
      return structuredClone(state.owner(token, ["access"]).accounts);
    },
    async getBalance(token, accountId) {
      const b = state.owner(token, ["access"]).accounts.find((a) => a.id === accountId)?.balance;
      if (!b) throw notFound();
      return structuredClone(b);
    },
    async listTransactions(token, accountId, limit = 20) {
      return structuredClone(state.owner(token, ["access"]).transactions.filter((x) => x.account_id === accountId).slice(0, limit));
    },
    async listDocuments(token, limit = 20) {
      const docs = state.owner(token, ["access", "sign"]).documents;
      for (const d of docs) state.document(token, d.id, ["access", "sign"]);
      return structuredClone([...docs].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, limit));
    },
    async listObligations(token) {
      return structuredClone(state.owner(token, ["access"]).obligations ?? []);
    },
    async listUnpaidInvoices(token, dueBefore) {
      const all = state.owner(token, ["access"]).invoices ?? [];
      return structuredClone(all.filter((i) => i.status === "unpaid" && (!dueBefore || i.due_date <= dueBefore)));
    },
    async getDocument(token, documentId) {
      return structuredClone(state.document(token, documentId, ["access", "sign"]));
    },
    async cancelDocument(token, documentId, key) {
      const remembered = state.idempotency.get(`cancel:${key}`);
      if (remembered) return structuredClone(remembered as Document);
      const doc = state.document(token, documentId, ["access"]);
      if (doc.status !== "DRAFT" && doc.status !== "AWAITING_SIGNATURE") {
        throw new ApiError(409, { code: "ALREADY_PROCESSED", message: "Документ уже обработан", details: { status: doc.status } });
      }
      state.setStatus(doc, "CANCELLED");
      for (const ch of state.challenges.values()) if (ch.documentId === doc.id) ch.used = true;
      state.idempotency.set(`cancel:${key}`, structuredClone(doc));
      return structuredClone(doc);
    },
    async phoneMessages(phoneToken, after) {
      const all = state.owner(phoneToken, ["phone"]).phone;
      const from = after ? all.findIndex((m) => m.id === after) + 1 : 0;
      return structuredClone(all.slice(from));
    },
    async listCards(token) {
      const data = state.owner(token, ["access"]);
      const main = data.accounts.find((a) => a.is_default) ?? data.accounts[0];
      if (!main) return [];
      if (state.bank === "b") return structuredClone(CARDS_B.filter((c) => c.account_id === main.id));
      // У заглушки одна карта к расчётному счёту: вид экрана «Карты» и без сервисов банка.
      return [
        {
          id: `card_${main.id}`,
          account_id: main.id,
          title: "Бизнес-карта",
          masked_number: "**** 4821",
          holder: data.client.short_name,
          status: "active",
          expires: "08/28",
          daily_limit: "3000.00",
          daily_used: "120.00",
          currency: "BYN",
        },
      ];
    },
    async capabilities(token) {
      state.profileOf(token, ["access"]);
      return parseCaps(CAPS[state.bank]);
    },
    async overdraft(token) {
      const main = state.owner(token, ["access"]).accounts[0];
      const found = parseOverdraft(OVERDRAFT[state.bank]);
      return found && main?.id === found.account_id ? found : null;
    },
  };
}

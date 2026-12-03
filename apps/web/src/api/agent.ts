import { bankHeaders } from "../bankChoice";
import type {
  AgentResponse,
  ChatRequest,
  DocumentChecks,
  SessionHistory,
  StepRecord,
  PlanStep,
  StreamError,
  StreamState,
} from "../contracts/agent_response";
import type { CodeChallenge, Document } from "../contracts/bank";
import type { JournalEvent } from "../contracts/journal";
import type { LlmExchange, PaymentPassport } from "../contracts/agent_response";
import { config } from "../config";
import { ApiError } from "./errors";
import { requestJson } from "./http";
import { readSse, type SseResult } from "./sse";

/** События потока POST /v1/chat/stream (CONTRACTS.md, раздел 6). */
export type ChatStreamEvent =
  | { type: "state"; data: StreamState; id?: string }
  | { type: "plan"; data: { plan: PlanStep[] }; id?: string }
  | { type: "step"; data: { step: StepRecord }; id?: string }
  | { type: "answer"; data: AgentResponse; id?: string }
  | { type: "error"; data: StreamError; id?: string };

export interface ConfirmSignInput {
  fingerprint: string;
  challenge_id?: string;
  code?: string;
}

/**
 * Помощник и модуль подтверждения. Чат и проверки — с access_token; подтверждение — с sign_token и только
 * по нажатию человека. phone_token сюда не передаётся никогда.
 */
/** Операция из реестра помощника (GET /v1/capabilities): что в реестре, то и на экране. */
export interface CapabilityOperation {
  name: string;
  catalog_no: number;
  title: string;
  section: string;
  /** READ — читает данные банка; DRAFT — готовит документ, который подписывает человек. Других классов нет. */
  risk: "READ" | "DRAFT";
  wave: number;
  enabled: boolean;
  /** Умеет ли её банк, в который вошёл человек; не сказано — умеет. */
  available?: boolean;
  example: string;
}

export interface Capabilities {
  operations: CapabilityOperation[];
  channels: string[];
  banks: { id: string; name?: string; active: boolean }[];
  models: { id: string; active: boolean }[];
}

/** Файл, приложенный к реплике (POST /v1/attachments): счёт PDF или фото. */
export interface AttachmentInfo {
  attachment_id: string;
  session_id: string;
  name: string;
  size: number;
  kind: "pdf" | "image" | "sheet";
}

/** Итог проверки целостности журнала (docs/15, раздел 3): одна строка для человека и поля для экрана. */
/** Табло стенда для жюри (docs/15, раздел 1): счётчики, QR картинкой, лента по шаблонам. */
export interface StandBoardData {
  link: string | null;
  qr: string | null;
  status: "live" | "rules" | "offline";
  participants: number;
  max_participants: number;
  messages: number;
  documents: number | null;
  attempts: number;
  refusals: number;
  fraud_stops: number;
  unsigned_out: number | null;
  feed: { kind: "joined" | "attempt" | "refused" | "fraud" | "draft"; n: number }[];
}

export interface JournalIntegrity {
  ok: boolean;
  records: number;
  last_seq: number;
  anchor_at: string | null;
  anchors_checked: string[];
  breach: { seq: number; kind: string } | null;
  duration_ms: number;
  line: string;
  note: string;
}

/** Разговор с сотрудником банка (docs/20, часть 2): кто на связи и новые сообщения. */
export interface HandoffState {
  id?: string;
  status: "none" | "waiting" | "active" | "closed";
  operator: string;
  messages: { n: number; at: string; author: "client" | "operator" | "system"; text: string; name: string }[];
  /** Сотрудник видит личные данные клиента — только с его согласия. */
  revealed?: boolean;
  /** Сотрудник попросил раскрыть данные, клиент ещё не ответил. */
  reveal_asked?: boolean;
}

/** Что останется, если подписать всё, что ждёт: готовые строки, числа посчитал сервер (apps/agent/sign_all.py). */
export interface ToSign {
  documents: number;
  lines: { text: string; tone: "calm" | "warn" }[];
}

/** Слова человека: эта реплика; с чего дело началось; чем он его уточнил — кнопкой или словами, по порядку. */
export interface TurnWords {
  text: string;
  asked?: string;
  answers?: string[];
}

export interface AssistantMode {
  rules_only: boolean;
  note: string | null;
  /** Предел сообщения для этого входа, знаков. */
  max_message?: number;
}

/** Недавний разговор клиента: как назван, когда говорили и говорит ли в нём сотрудник банка. */
export interface RecentTalk {
  session_id: string;
  title: string;
  at: string;
  human: HandoffState["status"];
  /** Сколько ответов сотрудника клиент в нём ещё не видел. */
  unread: number;
}

/** Где ответил сотрудник, а клиент ответа ещё не видел; open — ответ ещё может прийти. */
export interface HumanNews {
  items: { session_id: string; status: HandoffState["status"]; unread: number; operator: string; text: string; at: string }[];
  unread: number;
  open: boolean;
}

export interface AgentApi {
  /** Чем помощник отвечает сейчас: моделью или встроенными правилами (docs/21, раздел 1.2) — и сколько знаков он примет. */
  assistantMode(accessToken: string): Promise<AssistantMode>;
  /** «Если подписать все: на счёте останется …». */
  toSign(accessToken: string): Promise<ToSign>;
  /** Значения реквизитов по элементам pain.001 — паспорт: «Как это уйдёт в банк». */
  isoValues(accessToken: string, documentId: string): Promise<{ values: Record<string, string> }>;
  /** «Что умеет помощник»: операции, банки, каналы и модель — из реестра помощника (BACKLOG 3.10). */
  capabilities(accessToken: string): Promise<Capabilities>;
  streamChat(accessToken: string, req: ChatRequest, onEvent: (e: ChatStreamEvent) => void, signal?: AbortSignal): Promise<SseResult>;
  getTurn(accessToken: string, traceId: string): Promise<AgentResponse | null>;
  getSession(accessToken: string, sessionId: string): Promise<SessionHistory>;
  getDocumentChecks(accessToken: string, documentId: string): Promise<DocumentChecks>;
  confirmCode(signToken: string, documentId: string, fingerprint: string, idempotencyKey: string): Promise<CodeChallenge>;
  confirmSign(signToken: string, documentId: string, input: ConfirmSignInput, idempotencyKey: string): Promise<Document>;
  confirmStatus(signToken: string, documentId: string): Promise<Document>;
  /** Ответ на вопрос паузы антимошенника (docs/15, раздел 5): с этой минуты в банке идёт пауза. */
  confirmFraudAck(signToken: string, documentId: string, answer: "nobody" | "someone", idempotencyKey: string): Promise<Document>;
  /** Журнал запроса: события по порядку (BACKLOG 2.15). Чужой след — 404. */
  getTrace(accessToken: string, traceId: string): Promise<JournalEvent[]>;
  /** «Что видела модель»: обезличенные обращения к модели (BACKLOG 2.7). */
  getLlm(accessToken: string, traceId: string): Promise<LlmExchange[]>;
  getPassport(accessToken: string, documentId: string): Promise<PaymentPassport>;
  /** Одноразовая ссылка на бота Telegram: открыть — и чат привязан к этому клиенту (docs/15, раздел 2). */
  telegramLink(accessToken: string): Promise<{ code: string; expires_at: string; url: string | null }>;
  /** Проверка целостности всего журнала: цепочка отпечатков и якоря (docs/15, раздел 3). */
  verifyJournal(accessToken: string): Promise<JournalIntegrity>;
  /** Табло стенда; «Выпустить новый код»; «Сбросить стенд» (docs/15, раздел 1). */
  standBoard(accessToken: string): Promise<StandBoardData>;
  standRotate(accessToken: string): Promise<StandBoardData>;
  standReset(accessToken: string): Promise<StandBoardData>;
  /** Выгрузка журнала файлом JSONL. */
  exportTrace(accessToken: string, traceId: string): Promise<Blob>;
  /** Приложить файл к разговору (docs/14): нет разговора — сервис заведёт его и вернёт session_id. */
  uploadAttachment(accessToken: string, file: File, sessionId?: string | null): Promise<AttachmentInfo>;
  /** Сам файл — для миниатюры в карточке подписи: картинке в &lt;img&gt; пропуск не передать. */
  getAttachment(accessToken: string, attachmentId: string): Promise<Blob>;
  /** Оценка ответа: уходит в раздел «Оценки» пульта банка. */
  rate(accessToken: string, traceId: string, value: "good" | "bad", comment: string): Promise<{ value: string; thanks: string }>;
  /** С кем сейчас разговор: помощник, очередь или сотрудник; новые сообщения сотрудника. */
  handoff(accessToken: string, sessionId: string, after: number): Promise<HandoffState>;
  callHuman(accessToken: string, sessionId: string): Promise<HandoffState>;
  sayToHuman(accessToken: string, sessionId: string, text: string): Promise<HandoffState>;
  revealToHuman?(accessToken: string, sessionId: string, show: boolean): Promise<HandoffState>;
  /** Недавние разговоры этого клиента. */
  recentTalks(accessToken: string): Promise<{ items: RecentTalk[] }>;
  /** Ответы сотрудника, которых клиент ещё не видел. */
  humanNews(accessToken: string): Promise<HumanNews>;
  /** Что человек написал, слово в слово — для паспорта и журнала на его экране; ход забыт — 404. */
  turnWords(accessToken: string, traceId: string): Promise<TurnWords>;
}

const enc = encodeURIComponent;

export const agentPaths = {
  capabilities: "/capabilities",
  chatStream: "/chat/stream",
  turn: (traceId: string) => `/chat/turns/${enc(traceId)}`,
  session: (sessionId: string) => `/sessions/${enc(sessionId)}`,
  checks: (documentId: string) => `/documents/${enc(documentId)}/checks`,
  confirmCode: (documentId: string) => `/confirm/${enc(documentId)}/code`,
  confirmSign: (documentId: string) => `/confirm/${enc(documentId)}/sign`,
  confirmStatus: (documentId: string) => `/confirm/${enc(documentId)}/status`,
  confirmFraudAck: (documentId: string) => `/confirm/${enc(documentId)}/fraud-ack`,
  trace: (traceId: string) => `/traces/${enc(traceId)}`,
  llm: (traceId: string) => `/traces/${enc(traceId)}/llm`,
  exportTrace: (traceId: string) => `/traces/${enc(traceId)}/export`,
  verifyJournal: "/journal/verify",
  passport: (documentId: string) => `/documents/${enc(documentId)}/passport`,
  attachments: "/attachments",
  attachment: (attachmentId: string) => `/attachments/${enc(attachmentId)}`,
} as const;

const KNOWN = new Set(["state", "plan", "step", "answer", "error"]);

/** Разбор одного события потока; неизвестные и испорченные события пропускаются. */
export function toChatEvent(event: string, data: string, id?: string): ChatStreamEvent | null {
  if (!KNOWN.has(event)) return null;
  try {
    return { type: event, data: JSON.parse(data), id } as ChatStreamEvent;
  } catch {
    return null;
  }
}

export function feedbackApi(base: string, bank?: "tz"): Pick<AgentApi, "rate" | "handoff" | "callHuman" | "sayToHuman" | "revealToHuman"> {
  return {
    rate: (token, traceId, value, comment) => requestJson(base, `${agentPaths.turn(traceId)}/rating`, { bank, method: "POST", token, body: { value, comment } }),
    handoff: (token, sessionId, after) => requestJson(base, `${agentPaths.session(sessionId)}/handoff?after=${after}`, { bank, token }),
    callHuman: (token, sessionId) => requestJson(base, `${agentPaths.session(sessionId)}/handoff`, { bank, method: "POST", token, body: {} }),
    sayToHuman: (token, sessionId, text) => requestJson(base, `${agentPaths.session(sessionId)}/handoff/messages`, { bank, method: "POST", token, body: { text } }),
    revealToHuman: (token, sessionId, show) => requestJson(base, `${agentPaths.session(sessionId)}/handoff/reveal`, { bank, method: "POST", token, body: { show } }),
  };
}

export function createHttpAgentApi(base: string = config.agentBase): AgentApi {
  return {
    capabilities: (token) => requestJson<Capabilities>(base, agentPaths.capabilities, { token }),
    async streamChat(token, req, onEvent, signal) {
      let res: Response;
      try {
        res = await fetch(`${base}${agentPaths.chatStream}`, {
          method: "POST",
          headers: {
            Accept: "text/event-stream",
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
            "X-Channel": "web",
            ...bankHeaders(base),
          },
          body: JSON.stringify({ ...req, channel: "web" }),
          signal,
          credentials: "same-origin",
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") throw err;
        throw new ApiError(0, null, "network");
      }
      if (!res.ok || !res.body) {
        let body: unknown = null;
        try {
          body = await res.json();
        } catch {
          body = null;
        }
        const error = body && typeof body === "object" && "error" in body ? (body as { error: object }).error : null;
        throw new ApiError(res.status, error as never, res.statusText);
      }
      return readSse(
        res.body,
        (ev) => {
          const parsed = toChatEvent(ev.event, ev.data, ev.id);
          if (parsed) onEvent(parsed);
        },
        signal,
      );
    },
    async getTurn(token, traceId) {
      try {
        return await requestJson<AgentResponse>(base, agentPaths.turn(traceId), { token });
      } catch (err) {
        // 404 — помощник ещё работает над запросом (CONTRACTS.md, раздел 6).
        if (err instanceof ApiError && err.status === 404) return null;
        throw err;
      }
    },
    getSession: (token, sessionId) => requestJson<SessionHistory>(base, agentPaths.session(sessionId), { token }),
    getDocumentChecks: (token, id) => requestJson<DocumentChecks>(base, agentPaths.checks(id), { token }),
    confirmCode: (signToken, id, fingerprint, key) =>
      requestJson<CodeChallenge>(base, agentPaths.confirmCode(id), { method: "POST", token: signToken, body: { fingerprint }, idempotencyKey: key }),
    confirmSign: (signToken, id, input, key) =>
      requestJson<Document>(base, agentPaths.confirmSign(id), { method: "POST", token: signToken, body: input, idempotencyKey: key }),
    confirmStatus: (signToken, id) => requestJson<Document>(base, agentPaths.confirmStatus(id), { token: signToken }),
    ...feedbackApi(base),
    recentTalks: (token) => requestJson<{ items: RecentTalk[] }>(base, "/sessions", { token }),
    humanNews: (token) => requestJson<HumanNews>(base, "/handoffs", { token }),
    turnWords: (token, traceId) => requestJson<TurnWords>(base, `${agentPaths.turn(traceId)}/words`, { token }),
    verifyJournal: (token) => requestJson<JournalIntegrity>(base, agentPaths.verifyJournal, { token }),
    assistantMode: (token) => requestJson<AssistantMode>(base, "/assistant/mode", { token }),
    toSign: (token) => requestJson<ToSign>(base, "/to-sign", { token }),
    isoValues: (token, id) => requestJson<{ values: Record<string, string> }>(base, `/documents/${encodeURIComponent(id)}/iso`, { token }),
    standBoard: (token) => requestJson<StandBoardData>(base, "/stand/board", { token }),
    standRotate: (token) => requestJson<StandBoardData>(base, "/stand/code", { method: "POST", token, body: {} }),
    standReset: (token) => requestJson<StandBoardData>(base, "/stand/reset", { method: "POST", token, body: {} }),
    telegramLink: (token) => requestJson<{ code: string; expires_at: string; url: string | null }>(base, "/channels/telegram/link", { method: "POST", token, body: {} }),
    confirmFraudAck: (signToken, id, answer, key) =>
      requestJson<Document>(base, agentPaths.confirmFraudAck(id), { method: "POST", token: signToken, body: { answer }, idempotencyKey: key }),
    getTrace: async (token, traceId) => {
      const data = await requestJson<JournalEvent[] | { events?: JournalEvent[]; items?: JournalEvent[] }>(base, agentPaths.trace(traceId), { token });
      return Array.isArray(data) ? data : (data.events ?? data.items ?? []);
    },
    getLlm: (token, traceId) => requestJson<LlmExchange[]>(base, agentPaths.llm(traceId), { token }),
    getPassport: (token, id) => requestJson<PaymentPassport>(base, agentPaths.passport(id), { token }),
    async uploadAttachment(token, file, sessionId) {
      const form = new FormData();
      form.append("file", file, file.name);
      if (sessionId) form.append("session_id", sessionId);
      let res: Response;
      try {
        res = await fetch(`${base}${agentPaths.attachments}`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}`, "X-Channel": "web", ...bankHeaders(base) },
          body: form,
          credentials: "same-origin",
        });
      } catch {
        throw new ApiError(0, null, "network");
      }
      let body: unknown = null;
      try {
        body = await res.json();
      } catch {
        body = null;
      }
      if (!res.ok) {
        const error = body && typeof body === "object" && "error" in body ? (body as { error: object }).error : null;
        throw new ApiError(res.status, error as never, res.statusText);
      }
      return body as AttachmentInfo;
    },
    async getAttachment(token, attachmentId) {
      let res: Response;
      try {
        res = await fetch(`${base}${agentPaths.attachment(attachmentId)}`, {
          headers: { Authorization: `Bearer ${token}`, ...bankHeaders(base) },
          credentials: "same-origin",
        });
      } catch {
        throw new ApiError(0, null, "network");
      }
      if (!res.ok) throw new ApiError(res.status, null, res.statusText);
      return res.blob();
    },
    exportTrace: async (token, traceId) => {
      let res: Response;
      try {
        res = await fetch(`${base}${agentPaths.exportTrace(traceId)}`, { headers: { Authorization: `Bearer ${token}`, ...bankHeaders(base) }, credentials: "same-origin" });
      } catch {
        throw new ApiError(0, null, "network");
      }
      if (!res.ok) throw new ApiError(res.status, null, res.statusText);
      return res.blob();
    },
  };
}

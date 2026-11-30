// Клиент экрана «Два банка» (docs/21, часть 2, п. 4). Своя пара входов, по одному в каждый банк: в общую сессию вкладки
// они не попадают, живут только в памяти страницы. Берётся один пропуск — «чтение и черновики»; пропуск подписи и
// пропуск «телефона» отбрасываются сразу: подписать с этого экрана нельзя.
import { bankPaths } from "../api/bank";
import { agentPaths, toChatEvent } from "../api/agent";
import { ApiError } from "../api/errors";
import { newIdempotencyKey, requestJson } from "../api/http";
import { readSse } from "../api/sse";
import { bankHeaders, bankUrl, type BankId } from "../bankChoice";
import { parseCaps, type BankCapabilities } from "../bankCaps";
import { config } from "../config";
import type { AgentResponse } from "../contracts/agent_response";
import type { Document, LoginResult } from "../contracts/bank";
import type { BanksReport, Wire } from "./types";

/** Дома — демо-клиенты по кнопке; на сайте по ссылке — гость со своим учебным предпринимателем в каждом из банков. */
export type Mode = "home" | "public";

export interface Side {
  bank: BankId;
  token: string;
  client: string;
}

export interface TwoBanksClient {
  mode(): Promise<Mode>;
  enter(bank: BankId, mode: Mode): Promise<Side>;
  /**
   * Выход из банка: сначала отменяется черновик этого экрана, потом гаснет пропуск (наоборот банк отмену не примет).
   * Страница закрывается — запросы доживают сами.
   */
  leave(side: Side, draft: string | null): void;
  capabilities(side: Side): Promise<BankCapabilities | null>;
  /** Одна реплика в новом разговоре; `onStep` — что помощник делает сейчас. */
  ask(side: Side, text: string, onStep: (title: string) => void): Promise<AgentResponse>;
  document(side: Side, id: string): Promise<Document>;
  /** Экран убирает за собой: черновик прошлой фразы отменяется. */
  cancel(side: Side, id: string): Promise<void>;
  wire(side: Side, traceId: string): Promise<Wire | null>;
  report(side: Side): Promise<BanksReport | null>;
}

const CONFIG_URL = "/_serve/config";
export const LOGIN_PATH: Record<Mode, string> = { home: "/auth/demo-login", public: "/auth/guest-login" };
const ANSWER_TRIES = 20;
const ANSWER_PAUSE_MS = 1000;

async function orNull<T>(data: Promise<T>): Promise<T | null> {
  try {
    return await data;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

async function failure(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = ((await res.json()) as { error?: unknown }).error ?? null;
  } catch {
    body = null;
  }
  return new ApiError(res.status, body as never, res.statusText);
}

export function createHttpTwoBanks(): TwoBanksClient {
  return {
    async mode() {
      let res: Response;
      try {
        res = await fetch(CONFIG_URL, { credentials: "same-origin" });
      } catch {
        throw new ApiError(0, null, "network"); // не узнали — не угадываем: следующая фраза спросит снова
      }
      if (res.status >= 500) throw new ApiError(res.status, null, "config");
      // сервер разработки такого адреса не знает и отдаёт страницу — это «дома»
      if (!res.ok || !(res.headers.get("Content-Type") ?? "").includes("json")) return "home";
      const data = (await res.json().catch(() => null)) as { public?: unknown } | null;
      return data?.public === true ? "public" : "home";
    },

    async enter(bank, mode) {
      const body = mode === "home" ? { profile: "main" } : {};
      const got = await requestJson<LoginResult>(config.bankBase, LOGIN_PATH[mode], { method: "POST", body, bank });
      return { bank, token: got.access_token, client: got.client.short_name };
    },

    leave(side, draft) {
      const send = (path: string, headers: Record<string, string> = {}): Promise<unknown> =>
        fetch(bankUrl(`${config.bankBase}${path}`, side.bank), {
          method: "POST",
          keepalive: true,
          credentials: "same-origin",
          headers: { Authorization: `Bearer ${side.token}`, "Content-Type": "application/json", ...headers },
          body: "{}",
        }).catch(() => undefined);
      const out = () => void send(bankPaths.logout);
      if (draft) void send(bankPaths.cancel(draft), { "Idempotency-Key": newIdempotencyKey("two") }).then(out);
      else out();
    },

    capabilities: async (side) => parseCaps(await orNull(requestJson<unknown>(config.bankBase, bankPaths.capabilities, { token: side.token, bank: side.bank }))),

    async ask(side, text, onStep) {
      const url = `${config.agentBase}${agentPaths.chatStream}`;
      let res: Response;
      try {
        res = await fetch(url, {
          method: "POST",
          headers: { Accept: "text/event-stream", "Content-Type": "application/json", Authorization: `Bearer ${side.token}`, "X-Channel": "web", ...bankHeaders(url, side.bank) },
          body: JSON.stringify({ message: text, channel: "web" }),
          credentials: "same-origin",
        });
      } catch {
        throw new ApiError(0, null, "network");
      }
      if (!res.ok || !res.body) throw await failure(res);
      let trace = "";
      let answer: AgentResponse | null = null;
      try {
        await readSse(res.body, (raw) => {
          const ev = toChatEvent(raw.event, raw.data, raw.id);
          if (ev?.type === "state") trace = ev.data.trace_id ?? trace;
          if (ev?.type === "step" && ev.data.step.title) onStep(ev.data.step.title);
          if (ev?.type === "answer") answer = ev.data;
        });
      } catch {
        // поток оборвался — готовый ответ можно забрать по номеру хода
      }
      for (let i = 0; !answer && trace && i < ANSWER_TRIES; i += 1) {
        await new Promise((done) => setTimeout(done, ANSWER_PAUSE_MS));
        answer = await orNull(requestJson<AgentResponse>(config.agentBase, agentPaths.turn(trace), { token: side.token, bank: side.bank }));
      }
      if (!answer) throw new ApiError(0, null, "no_answer");
      return answer;
    },

    document: (side, id) => requestJson<Document>(config.bankBase, bankPaths.document(id), { token: side.token, bank: side.bank }),

    async cancel(side, id) {
      await requestJson<Document>(config.bankBase, bankPaths.cancel(id), { method: "POST", token: side.token, body: {}, idempotencyKey: newIdempotencyKey("two"), bank: side.bank });
    },

    wire: (side, traceId) => orNull(requestJson<Wire>(config.agentBase, `${agentPaths.turn(traceId)}/wire`, { token: side.token, bank: side.bank })),
    report: (side) => orNull(requestJson<BanksReport>(config.agentBase, "/banks/report", { token: side.token, bank: side.bank })),
  };
}

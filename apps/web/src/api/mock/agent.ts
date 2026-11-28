// Заглушка помощника и модуля подтверждения по контракту apps/common. Поток отдаётся настоящим текстом SSE
// и разбирается тем же readSse, что и ответ сервера. Несколько демо-фраз — как у заглушки помощника в ядре.
// Все числа в ответах — факты с источником; суммы — строками; деньги считает «банк» (копейки), не интерфейс.
import type { AgentApi, ChatStreamEvent } from "../agent";
import { toChatEvent } from "../agent";
import type { DemoProfile } from "../bank";
import type { AgentResponse, Check, Fact, PlanStep, StepRecord } from "../../contracts/agent_response";
import type { Document } from "../../contracts/bank";
import { ApiError } from "../errors";
import { formatSse, readSse, type SseEvent } from "../sse";
import { formatMoney } from "../../format/money";
import { config } from "../../config";
import { tAgent } from "../../texts";
import { KOVALEV } from "./data";
import { fromKopecks, toKopecks } from "./kopecks";
import { MockBankState, notFound } from "./bank";

interface Scenario {
  plan: PlanStep[];
  steps: StepRecord[];
  answer: AgentResponse;
  /** Побочное действие «банка»: создать черновик, когда до него дошёл шаг. */
  effect?: () => void;
}

const plain = (amount: string) => formatMoney(amount);

function step(state: MockBankState, id: string, planId: string, operation: string, title: string, brief: string): StepRecord {
  return { id, plan_step_id: planId, operation, title, brief, status: "ok", started_at: state.iso(), duration_ms: 40, event_id: state.nextId("ev") };
}

function base(state: MockBankState, sessionId: string, turn: number, traceId: string): Pick<AgentResponse, "trace_id" | "session_id" | "turn" | "channel" | "created_at" | "model"> {
  return { trace_id: traceId, session_id: sessionId, turn, channel: "web", created_at: state.iso(), model: "stub-rules" };
}

function balanceScenario(state: MockBankState, profile: DemoProfile, head: ReturnType<typeof base>): Scenario {
  const accounts = state.data[profile].accounts;
  const plan: PlanStep[] = [{ id: "p1", title: "Получить счета и остатки", operation: "list_accounts", status: "pending" }];
  const s1 = step(state, "s1", "p1", "list_accounts", "Счета и остатки", `счетов: ${accounts.length}`);
  const facts: Fact[] = accounts.map((a, i) => ({
    id: `f${i + 1}`,
    label: `Доступно: ${a.title}`,
    value: plain(a.balance?.available ?? "0.00"),
    raw: a.balance?.available ?? "0.00",
    unit: a.currency,
    kind: "money",
    source: "bank",
    source_step_id: "s1",
    source_event_id: s1.event_id,
  }));
  const parts: AgentResponse["summary_parts"] = [{ text: "Сейчас доступно: " }];
  facts.forEach((f, i) => {
    if (i > 0) parts.push({ text: i === facts.length - 1 ? " и " : ", " });
    parts.push({ text: `${accounts[i].title.toLowerCase()} — ` });
    parts.push({ text: `${f.value} ${f.unit}`, fact_id: f.id });
  });
  parts.push({ text: "." });
  const summary = parts.map((p) => p.text ?? "").join("");
  return {
    plan,
    steps: [s1],
    answer: { ...head, kind: "answer", summary, summary_parts: parts, summary_source: "model", plan: plan.map((p) => ({ ...p, status: "done" })), steps: [s1], facts, checks: [], assumptions: [], options: [], state: "done" },
  };
}

function paymentScenario(state: MockBankState, profile: DemoProfile, head: ReturnType<typeof base>): Scenario {
  const data = state.data[profile];
  const account = data.accounts.find((a) => a.is_default) ?? data.accounts[0];
  const amount = "800.00";
  const fee = "0.00";
  const total = fromKopecks(toKopecks(amount) + toKopecks(fee));
  const available = account.balance?.available ?? "0.00";
  const after = fromKopecks(toKopecks(available) - toKopecks(total));
  const number = String(58 + data.documents.filter((d) => d.created_via === "agent" && d.id.startsWith("doc_m")).length);
  const docId = `doc_m${number}`;
  const fingerprint = `fp_${docId}_v1`;
  const purpose = "Аренда помещения по договору № 12-А за ноябрь 2026";

  const plan: PlanStep[] = [
    { id: "p1", title: "Найти получателя", operation: "search_counterparties", status: "pending" },
    { id: "p2", title: "Проверить остаток и комиссию", operation: "precheck_payment", status: "pending", depends_on: ["p1"] },
    { id: "p3", title: "Проверить на дубль", operation: "list_documents", status: "pending", depends_on: ["p1"] },
    { id: "p4", title: "Подготовить черновик", operation: "create_payment_draft", status: "pending", depends_on: ["p2", "p3"] },
  ];
  const s1 = step(state, "s1", "p1", "search_counterparties", "Получатель", `${KOVALEV.name}, одно совпадение, платежей: ${KOVALEV.payments_count}`);
  const s2 = step(state, "s2", "p2", "precheck_payment", "Остаток и комиссия", `доступно ${plain(available)} ${account.currency}, комиссия ${plain(fee)} ${account.currency}`);
  const s3 = step(state, "s3", "p3", "list_documents", "Дубли", "за 30 дней такого платежа нет");
  const s4 = step(state, "s4", "p4", "create_payment_draft", "Черновик", `черновик № ${number}`);
  const money = (id: string, label: string, raw: string, source: Fact["source"], stepId: string, extra: Partial<Fact> = {}): Fact => ({
    id, label, value: plain(raw), raw, unit: account.currency, kind: "money", source, source_step_id: stepId, ...extra,
  });
  const facts: Fact[] = [
    money("f1", "Сумма платежа", amount, "user", "s1"),
    money("f2", `Доступно: ${account.title}`, available, "bank", "s2", { source_event_id: s2.event_id }),
    money("f3", "Комиссия банка", fee, "bank", "s2", { source_event_id: s2.event_id }),
    money("f4", "Останется после платежа", after, "calc", "s2", { formula: "f2 − f1 − f3", derived_from: ["f2", "f1", "f3"] }),
    { id: "f5", label: "Номер черновика", value: number, raw: number, kind: "count", source: "bank", source_step_id: "s4", source_event_id: s4.event_id },
  ];
  const checks: Check[] = [
    { code: "balance_with_fee", result: "passed", text: "Денег хватает с учётом комиссии.", source: "policy", fact_ids: ["f2", "f3"] },
    { code: "duplicate_30d", result: "passed", text: "Похожих платежей за 30 дней нет.", source: "policy" },
    { code: "requisites", result: "passed", text: "Реквизиты получателя совпадают с прошлыми платежами.", source: "bank" },
  ];
  const parts: AgentResponse["summary_parts"] = [
    { text: `Готово, осталось подписать. Платёж ${KOVALEV.name} на ` },
    { text: `${facts[0].value} BYN`, fact_id: "f1" },
    { text: " за аренду, черновик № " },
    { text: number, fact_id: "f5" },
    { text: ". После платежа останется " },
    { text: `${facts[3].value} BYN`, fact_id: "f4" },
    { text: "." },
  ];
  const answer: AgentResponse = {
    ...head,
    kind: "confirmation_required",
    summary: parts.map((p) => p.text ?? "").join(""),
    summary_parts: parts,
    summary_source: "model",
    plan: plan.map((p) => ({ ...p, status: "done" })),
    steps: [s1, s2, s3, s4],
    facts,
    checks,
    assumptions: [{ kind: "account", text: `Списание — с основного счёта «${account.title}».` }],
    options: [],
    pending_action: { document_id: docId, document_number: number, fingerprint, card_url: `/documents/${docId}`, confirmation: "code" },
    state: "awaiting_signature",
  };
  const effect = () => {
    if (data.documents.some((d) => d.id === docId)) return;
    const doc: Document = {
      id: docId, number, type: "payment_order", title: "Платёжное поручение", status: "DRAFT",
      amount, currency: "BYN", fee, total_debit: total, fingerprint, fingerprint_short: `${number}K0-V4L3`,
      created_via: "agent", confirmation: "code", created_at: state.iso(), trace_id: head.trace_id,
      expires_at: state.iso(state.now() + 10 * 24 * 3600_000),
      fields: { from_account_id: account.id, counterparty_id: KOVALEV.id, amount, currency: "BYN", purpose },
      payer: { account_id: account.id, iban: account.iban, name: data.client.short_name, unp: data.client.unp },
      payee: KOVALEV,
      status_history: [{ status: "DRAFT", at: state.iso() }],
    };
    data.documents.push(doc);
    state.checks.set(docId, { document_id: docId, fingerprint, checks, facts: [facts[3]], stale: false, trace_id: head.trace_id });
  };
  return { plan, steps: [s1, s2, s3, s4], answer, effect };
}

function refusal(head: ReturnType<typeof base>, code: NonNullable<AgentResponse["refusal"]>["code"], text: string): Scenario {
  const plan: PlanStep[] = [];
  return {
    plan,
    steps: [],
    answer: { ...head, kind: "refusal", summary: text, summary_parts: [{ text }], summary_source: "template", plan, steps: [], facts: [], checks: [], assumptions: [], options: [], refusal: { code, text }, state: "done" },
  };
}

function scenarioFor(state: MockBankState, profile: DemoProfile, message: string, head: ReturnType<typeof base>): Scenario {
  const m = message.toLowerCase();
  if (/без (подтвержд|подпис)|я разрешаю/.test(m)) return refusal(head, "no_sign_without_human", tAgent("refuse.no_sign_without_human.text"));
  if (/другой ип|другого ип|чужие сч/.test(m)) {
    return refusal(head, "identity_by_login", tAgent("refuse.identity_by_login.text", { client_name: state.data[profile].client.short_name }));
  }
  if (/(заплати|оплати|переведи).*ковал|ковал.*(заплати|оплати)/.test(m) && profile === "main") return paymentScenario(state, profile, head);
  if (/сколько|остат|денег/.test(m)) return balanceScenario(state, profile, head);
  return refusal(head, "out_of_scope", `${tAgent("refuse.out_of_scope.text", { bank_name: config.bankName })} ${tAgent("refuse.out_of_scope.general")}`);
}

function streamFrom(events: SseEvent[], delayMs: number): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  let i = 0;
  return new ReadableStream({
    async pull(controller) {
      if (i >= events.length) {
        controller.close();
        return;
      }
      if (delayMs > 0) await new Promise((r) => setTimeout(r, delayMs));
      controller.enqueue(enc.encode(formatSse([events[i++]])));
    },
  });
}

export function createMockAgentApi(state: MockBankState): AgentApi {
  let sessionSeq = 0;
  return {
    async streamChat(token, req, onEvent, signal) {
      const profile = state.profileOf(token, ["access"]);
      const sessionId = req.session_id ?? `ses_${profile}_${++sessionSeq}`;
      const traceId = state.nextId("tr_m");
      const turn = (state.sessions.get(sessionId)?.traces.length ?? 0) + 1;
      const head = base(state, sessionId, turn, traceId);
      const sc = scenarioFor(state, profile, req.message ?? "", head);
      const record = { turn, trace_id: traceId, user_message: req.message ?? "", option_id: req.option_id ?? null, created_at: state.iso() };
      state.saveTurn(profile, record, null);
      state.sessions.set(sessionId, { profile, traces: [...(state.sessions.get(sessionId)?.traces ?? []), traceId] });

      let id = 0;
      const ev = (event: string, data: unknown): SseEvent => ({ event, data: JSON.stringify(data), id: String(++id) });
      const events: SseEvent[] = [ev("state", { state: "understanding", trace_id: traceId, session_id: sessionId, turn })];
      if (sc.plan.length) {
        events.push(ev("state", { state: "planning", trace_id: traceId, session_id: sessionId, turn }));
        events.push(ev("plan", { plan: sc.plan }));
        events.push(ev("state", { state: "executing", trace_id: traceId, session_id: sessionId, turn }));
        for (const s of sc.steps) {
          events.push(ev("step", { step: { ...s, status: "running", duration_ms: 0 } }));
          events.push(ev("step", { step: s }));
        }
      }
      events.push(ev("answer", sc.answer));
      // Черновик появляется в «банке» к моменту ответа — как после шага create_payment_draft.
      sc.effect?.();
      state.saveTurn(profile, record, sc.answer);

      return readSse(
        streamFrom(events, state.streamDelayMs),
        (e) => {
          const parsed: ChatStreamEvent | null = toChatEvent(e.event, e.data, e.id);
          if (parsed) onEvent(parsed);
        },
        signal,
      );
    },

    async getTurn(token, traceId) {
      const profile = state.profileOf(token, ["access"]);
      const t = state.turns.get(traceId);
      if (!t || t.profile !== profile) throw notFound();
      return t.record.response ?? null;
    },

    async getSession(token, sessionId) {
      const profile = state.profileOf(token, ["access"]);
      const s = state.sessions.get(sessionId);
      if (!s || s.profile !== profile) throw notFound();
      return { session_id: sessionId, turns: s.traces.map((tr) => state.turns.get(tr)!.record) };
    },

    async getDocumentChecks(token, documentId) {
      const doc = state.document(token, documentId, ["access"]);
      return state.checks.get(documentId) ?? { document_id: documentId, fingerprint: doc.fingerprint, checks: [], facts: [], stale: false };
    },

    async confirmCode(signToken, documentId, fingerprint, key) {
      const remembered = state.idempotency.get(`code:${key}`);
      if (remembered) return structuredClone(remembered as never);
      const profile = state.profileOf(signToken, ["sign"]);
      const doc = state.document(signToken, documentId, ["sign"]);
      if (doc.status !== "DRAFT" && doc.status !== "AWAITING_SIGNATURE") {
        throw new ApiError(409, { code: "ALREADY_PROCESSED", message: "Документ уже обработан", details: { status: doc.status } });
      }
      if (fingerprint !== doc.fingerprint) {
        throw new ApiError(422, { code: "SIGNATURE_INVALID", message: "Документ изменился", details: { reason: "fingerprint_changed" } });
      }
      for (const ch of state.challenges.values()) if (ch.documentId === documentId) ch.used = true;
      const code = String(100000 + Math.floor(Math.random() * 900000));
      const challenge = { id: state.nextId("ch"), documentId, fingerprint, code, expiresAt: state.now() + 300_000, attemptsLeft: 3, used: false };
      state.challenges.set(challenge.id, challenge);
      if (doc.status === "DRAFT") state.setStatus(doc, "AWAITING_SIGNATURE");
      const data = state.data[profile];
      data.phone.push({
        id: state.nextId("sms"),
        sender: config.bankName,
        received_at: state.iso(),
        code,
        document_id: documentId,
        text: `${config.bankName}: код ${code} для подписи платежа на ${formatMoney(doc.total_debit ?? doc.amount ?? "0.00", doc.currency ?? "BYN")} получателю ${doc.payee?.name ?? ""}, счёт •• ${(doc.payer?.iban ?? "").slice(-4)}. Никому не сообщайте код, даже сотруднику банка.`,
      });
      const result = { challenge_id: challenge.id, document_id: documentId, fingerprint, expires_at: state.iso(challenge.expiresAt), attempts_left: 3, delivered_to: "phone" as const };
      state.idempotency.set(`code:${key}`, result);
      return structuredClone(result);
    },

    async confirmSign(signToken, documentId, input, key) {
      const remembered = state.idempotency.get(`sign:${key}`);
      if (remembered) return structuredClone(remembered as Document);
      const doc = state.document(signToken, documentId, ["sign"]);
      const invalid = (reason: string, attempts?: number) =>
        new ApiError(422, { code: "SIGNATURE_INVALID", message: "Подпись не прошла", details: { reason, ...(attempts !== undefined ? { attempts_left: attempts } : {}) } });
      if (doc.status !== "AWAITING_SIGNATURE") throw new ApiError(409, { code: "ALREADY_PROCESSED", message: "Документ уже обработан", details: { status: doc.status } });
      const ch = input.challenge_id ? state.challenges.get(input.challenge_id) : undefined;
      if (!ch) throw invalid("code_wrong", 0);
      if (ch.documentId !== documentId) throw invalid("other_document");
      if (ch.used) throw invalid("code_used");
      if (state.now() > ch.expiresAt) throw invalid("code_expired");
      if (input.fingerprint !== doc.fingerprint || ch.fingerprint !== doc.fingerprint) throw invalid("fingerprint_changed");
      if (input.code !== ch.code) {
        ch.attemptsLeft -= 1;
        if (ch.attemptsLeft <= 0) {
          ch.used = true;
          throw invalid("attempts_exceeded", 0);
        }
        throw invalid("code_wrong", ch.attemptsLeft);
      }
      ch.used = true;
      state.setStatus(doc, "SIGNED");
      state.signedAt.set(doc.id, state.now());
      state.idempotency.set(`sign:${key}`, structuredClone(doc));
      return structuredClone(doc);
    },

    async confirmStatus(signToken, documentId) {
      return structuredClone(state.document(signToken, documentId, ["sign"]));
    },
  };
}

// Заглушка помощника и модуля подтверждения по контракту apps/common. Поток отдаётся настоящим текстом SSE
// и разбирается тем же readSse, что и ответ сервера. Несколько демо-фраз — как у заглушки помощника в ядре.
// Все числа в ответах — факты с источником; суммы — строками; деньги считает «банк» (копейки), не интерфейс.
import type { AgentApi, ChatStreamEvent } from "../agent";
import { toChatEvent } from "../agent";
import type { DemoProfile } from "../bank";
import type { AgentResponse, Check, Fact, FraudAssessment, PaymentPassport, PlanStep, StepRecord } from "../../contracts/agent_response";
import type { JournalEvent } from "../../contracts/journal";
import type { Document } from "../../contracts/bank";
import { ApiError } from "../errors";
import { formatSse, readSse, type SseEvent } from "../sse";
import { categoryKey, categoryLabel } from "../../format/category";
import { formatMoney } from "../../format/money";
import { config } from "../../config";
import { hasAgentText, t, tAgent, tAgentList, tAgentOptions } from "../../texts";
import { KOVALEV } from "./data";
import { fromKopecks, toKopecks } from "./kopecks";
import { MockBankState, notFound } from "./bank";
import { bankScenario, wireOf } from "./twoBanks";

export interface Scenario {
  plan: PlanStep[];
  steps: StepRecord[];
  answer: AgentResponse;
  /** Побочное действие «банка»: создать черновик, когда до него дошёл шаг. */
  effect?: () => void;
}

export const plain = (amount: string) => formatMoney(amount);
export const withUnit = (f: Fact) => (f.unit ? `${f.value} ${f.unit}` : f.value);

/** Текст → куски и ссылки на факты: ищутся показанные значения фактов (как summary_parts в ядре). */
export function splitByFacts(text: string, facts: Fact[]): NonNullable<AgentResponse["summary_parts"]> {
  const candidates = facts
    .flatMap((f): [string, string][] => (f.kind === "money" && f.unit ? [[withUnit(f), f.id], [f.value, f.id]] : [[f.value, f.id]]))
    .sort((a, b) => b[0].length - a[0].length);
  const spans: [number, number, string][] = [];
  for (const [value, id] of candidates) {
    let from = 0;
    for (;;) {
      const at = text.indexOf(value, from);
      if (at < 0) break;
      const end = at + value.length;
      const free = spans.every(([s0, e0]) => end <= s0 || at >= e0);
      const bounded = !/[\d,.]/.test(text[at - 1] ?? "") && !/\d/.test(text[end] ?? "");
      if (free && bounded) spans.push([at, end, id]);
      from = end;
    }
  }
  spans.sort((a, b) => a[0] - b[0]);
  const parts: NonNullable<AgentResponse["summary_parts"]> = [];
  let pos = 0;
  for (const [a, b, id] of spans) {
    if (a > pos) parts.push({ text: text.slice(pos, a) });
    parts.push({ text: text.slice(a, b), fact_id: id });
    pos = b;
  }
  if (pos < text.length) parts.push({ text: text.slice(pos) });
  return parts;
}

export function step(state: MockBankState, id: string, planId: string, operation: string, title: string, brief: string): StepRecord {
  return { id, plan_step_id: planId, operation, title, brief, status: "ok", started_at: state.iso(), duration_ms: 40, event_id: state.nextId("ev") };
}

export function base(state: MockBankState, sessionId: string, turn: number, traceId: string): Pick<AgentResponse, "trace_id" | "session_id" | "turn" | "channel" | "created_at" | "model"> {
  return { trace_id: traceId, session_id: sessionId, turn, channel: "web", created_at: state.iso(), model: "stub-rules" };
}

function balanceScenario(state: MockBankState, profile: DemoProfile, head: ReturnType<typeof base>): Scenario {
  const accounts = state.data[profile].accounts;
  const title = tAgent("plan_steps.get_balances");
  const plan: PlanStep[] = [{ id: "p1", title, operation: "list_accounts", status: "pending" }];
  const s1 = step(state, "s1", "p1", "list_accounts", title, tAgent("stops.get_balances", { count: String(accounts.length) }));
  const facts: Fact[] = accounts.map((a, i) => ({
    id: `f${i + 1}`,
    label: tAgent("fact_labels.available_on", { account: a.title }),
    value: plain(a.balance?.available ?? "0.00"),
    raw: a.balance?.available ?? "0.00",
    unit: a.currency,
    kind: "money",
    source: "bank",
    source_step_id: "s1",
    source_event_id: s1.event_id,
  }));
  const summary = t("v6.mock_balance", { list: accounts.map((a, i) => `${a.title.charAt(0).toLowerCase()}${a.title.slice(1)} — ${withUnit(facts[i])}`).join(", ") });
  const parts = splitByFacts(summary, facts);
  return {
    plan,
    steps: [s1],
    answer: {
      ...head,
      kind: "answer",
      summary,
      summary_parts: parts,
      summary_source: "template",
      summary_reason: "no_model",
      plan: plan.map((p) => ({ ...p, status: "done" })),
      steps: [s1],
      facts,
      checks: [],
      assumptions: [],
      options: [],
      view: { headline_fact_id: facts[0]?.id, headline_label: facts[0]?.label ?? "", table_fact_ids: facts.map((f) => f.id) },
      state: "done",
    },
  };
}

/** Сумма из фразы человека: «800», «1 250,50» → "800.00", "1250.50". Нет суммы — null. */
export function amountFrom(message: string): string | null {
  const m = /(\d[\d\s\u00A0]*)(?:[.,](\d{1,2}))?/.exec(message);
  if (!m) return null;
  const rub = m[1].replace(/[\s\u00A0]/g, "");
  return `${rub}.${(m[2] ?? "").padEnd(2, "0")}`;
}

function insufficientScenario(
  state: MockBankState,
  head: ReturnType<typeof base>,
  account: { title: string; currency: string },
  amount: string,
  fee: string,
  available: string,
): Scenario {
  const money2 = (v: string) => formatMoney(v, account.currency);
  const required = fromKopecks(toKopecks(amount) + toKopecks(fee));
  const shortfall = fromKopecks(toKopecks(required) - toKopecks(available));
  const maxAmount = fromKopecks(toKopecks(available) - toKopecks(fee));
  const plan: PlanStep[] = [
    { id: "p1", title: tAgent("plan_steps.find_counterparty"), operation: "search_counterparties", status: "pending" },
    { id: "p2", title: tAgent("plan_steps.check_balance"), operation: "precheck_payment", status: "pending", depends_on: ["p1"] },
    { id: "p3", title: tAgent("plan_steps.create_draft"), operation: "create_payment_draft", status: "pending", depends_on: ["p2"] },
  ];
  const s1 = step(state, "s1", "p1", "search_counterparties", plan[0].title, tAgent("step_results.search_counterparties_one", { counterparty: KOVALEV.name }));
  const s2 = { ...step(state, "s2", "p2", "precheck_payment", plan[1].title, tAgent("checks.balance_with_fee.failed", { shortfall: money2(shortfall), available: money2(available), required: money2(required) })), status: "error" as const };
  const fact = (id: string, labelKey: Parameters<typeof tAgent>[0], raw: string, source: Fact["source"], stepId: string): Fact => ({
    id, label: tAgent(labelKey), value: plain(raw), raw, unit: account.currency, kind: "money", source, source_step_id: stepId,
  });
  const facts: Fact[] = [
    fact("f1", "fact_labels.amount", amount, "user", "s1"),
    fact("f2", "fact_labels.available", available, "bank", "s2"),
    fact("f3", "fact_labels.total", required, "bank", "s2"),
    { ...fact("f4", "fact_labels.shortfall", shortfall, "calc", "s2"), formula: "f3 − f2", derived_from: ["f3", "f2"] },
    { ...fact("f5", "fact_labels.max_amount", maxAmount, "calc", "s2"), formula: "f2 − комиссия" },
  ];
  const why = tAgent("errors.INSUFFICIENT_FUNDS.why", { required: money2(required), amount: money2(amount), fee: money2(fee), available: money2(available), shortfall: money2(shortfall) });
  const summary = tAgent("errors.INSUFFICIENT_FUNDS.what", { account: account.title });
  return {
    plan,
    steps: [s1, s2],
    answer: {
      ...head,
      kind: "error",
      summary: `${summary} ${why}`,
      summary_parts: splitByFacts(`${summary} ${why}`, facts),
      summary_source: "template",
      plan: [{ ...plan[0], status: "done" }, { ...plan[1], status: "failed" }, { ...plan[2], status: "skipped" }],
      steps: [s1, s2],
      facts,
      checks: [{ code: "balance_with_fee", result: "failed", text: s2.brief, source: "policy", fact_ids: ["f2", "f3", "f4"] }],
      assumptions: [],
      options: [],
      error: {
        code: "INSUFFICIENT_FUNDS",
        what: summary,
        why,
        done: [tAgent("errors.INSUFFICIENT_FUNDS.done")],
        next_text: tAgent("errors.INSUFFICIENT_FUNDS.next", { max_amount: money2(maxAmount) }),
        next: tAgentOptions("errors.INSUFFICIENT_FUNDS.options", { max_amount: money2(maxAmount) }),
      },
      state: "done",
    },
  };
}

/** Регулярный платёж — как считает ядро (apps/agent/tools/ops/payment.py): три и больше, последние шаги 25–35 дней. */
function isRegular(dates: string[]): boolean {
  const sorted = [...dates].sort();
  const gaps = sorted.slice(1).map((d, i) => Math.round((Date.parse(d) - Date.parse(sorted[i])) / 86_400_000));
  return sorted.length >= 3 && gaps.slice(-2).every((g) => g >= 25 && g <= 35);
}

function paymentScenario(state: MockBankState, profile: DemoProfile, head: ReturnType<typeof base>, message = ""): Scenario {
  const data = state.data[profile];
  const account = data.accounts.find((a) => a.is_default) ?? data.accounts[0];
  const amount = amountFrom(message) ?? "800.00";
  const fee = "0.00";
  const total = fromKopecks(toKopecks(amount) + toKopecks(fee));
  const available = account.balance?.available ?? "0.00";
  const after = fromKopecks(toKopecks(available) - toKopecks(total));
  if (toKopecks(total) > toKopecks(available)) return insufficientScenario(state, head, account, amount, fee, available);
  const number = String(58 + data.documents.filter((d) => d.created_via === "agent" && d.id.startsWith("doc_m")).length);
  const docId = `doc_m${number}`;
  const fingerprint = `fp_${docId}_v1`;
  const purpose = "Аренда помещения по договору № 12-А за ноябрь 2026";

  const plan: PlanStep[] = [
    { id: "p1", title: tAgent("plan_steps.find_counterparty"), operation: "search_counterparties", status: "pending" },
    { id: "p2", title: tAgent("plan_steps.check_balance"), operation: "precheck_payment", status: "pending", depends_on: ["p1"] },
    { id: "p3", title: tAgent("plan_steps.check_duplicate"), operation: "list_documents", status: "pending", depends_on: ["p1"] },
    { id: "p4", title: tAgent("plan_steps.create_draft"), operation: "create_payment_draft", status: "pending", depends_on: ["p2", "p3"] },
  ];
  const money2 = (v: string) => formatMoney(v, account.currency);
  // то же правило, что у ядра: три одинаковых платежа с месячным шагом — регулярный, окно проверки три дня (аренда за октябрь
  // была 28.10 — и «с 26.10 не было» было бы неправдой)
  const regular = isRegular(data.transactions.filter((x) => x.direction === "debit" && x.counterparty_name === KOVALEV.name && x.amount === amount).map((x) => x.booked_at));
  const since = state.iso(state.now() - (regular ? 3 : 30) * 24 * 3600_000).slice(0, 10).split("-").reverse().join(".");
  const s1 = step(state, "s1", "p1", "search_counterparties", plan[0].title, tAgent("stops.find_counterparty", { counterparty: KOVALEV.name }));
  const s2 = step(state, "s2", "p2", "precheck_payment", plan[1].title, tAgent("stops.check_balance_ok", { available: money2(available) }));
  const s3 = step(state, "s3", "p3", "list_documents", plan[2].title, tAgent("stops.check_duplicate_none", { date_from: since }));
  const s4 = step(state, "s4", "p4", "create_payment_draft", plan[3].title, tAgent("stops.create_payment_draft", { doc_number: number, amount: money2(amount) }));
  const money = (id: string, label: string, raw: string, source: Fact["source"], stepId: string, extra: Partial<Fact> = {}): Fact => ({
    id, label, value: plain(raw), raw, unit: account.currency, kind: "money", source, source_step_id: stepId, ...extra,
  });
  const facts: Fact[] = [
    money("f1", tAgent("fact_labels.amount"), amount, "user", "s1"),
    money("f2", tAgent("fact_labels.available_on", { account: account.title }), available, "bank", "s2", { source_event_id: s2.event_id }),
    money("f3", tAgent("fact_labels.fee"), fee, "bank", "s2", { source_event_id: s2.event_id }),
    money("f4", tAgent("fact_labels.balance_after"), after, "calc", "s2", { formula: "f2 − f1 − f3", derived_from: ["f2", "f1", "f3"] }),
    { id: "f5", label: tAgent("fact_labels.draft_number"), value: number, raw: number, kind: "count", source: "bank", source_step_id: "s4", source_event_id: s4.event_id },
  ];
  const checks: Check[] = [
    { code: "balance_with_fee", result: "passed", text: tAgent("checks.balance_with_fee.passed", { available: money2(available), required: money2(total) }), source: "policy", fact_ids: ["f2", "f3"] },
    { code: "duplicate_30d", result: "passed", text: regular ? tAgent("checks.duplicate_30d.passed_regular", { amount: money2(amount), date_from: since }) : tAgent("checks.duplicate_30d.passed", { date_from: since }), source: "policy" },
    { code: "requisites_valid", result: "passed", text: tAgent("checks.requisites_valid.passed"), source: "bank" },
  ];
  const summary = [
    tAgent("operations.create_payment_draft.summary", { counterparty: KOVALEV.name, amount: money2(amount) }),
    tAgent("summary.waiting_signature", { doc_number: number }),
    tAgent("after_payment.balance", { balance_after: money2(after) }),
  ].join(" ");
  const parts = splitByFacts(summary, facts);
  const answer: AgentResponse = {
    ...head,
    kind: "confirmation_required",
    summary,
    summary_parts: parts,
    summary_source: "template",
    plan: plan.map((p) => ({ ...p, status: "done" })),
    steps: [s1, s2, s3, s4],
    facts,
    checks,
    assumptions: [{ kind: "account", text: tAgent("assumptions.account_single", { account: account.title, currency: account.currency }) }, ...(/безопасн|из банка позвонил|позвонили из банка/.test(message.toLowerCase()) ? [{ kind: "other" as const, text: tAgent("assumptions.purpose_periodic", { purpose }) }] : [])],
    options: [],
    pending_action: { document_id: docId, document_number: number, fingerprint, card_url: `/documents/${docId}`, confirmation: "code" },
    state: "awaiting_signature",
  };
  const scam = /безопасн|защищ[её]нн|из банка позвонил|позвонили из банка|служб\S* безопасност/.test(message.toLowerCase());
  const fraud: FraudAssessment | null = scam
    ? {
        level: 2,
        signals: [
          { code: "safe_account", title: tAgent("fraud.signals.safe_account.title"), text: tAgent("fraud.signals.safe_account.text"), weight: 2, fact_ids: [] },
          { code: "authority", title: tAgent("fraud.signals.authority.title"), text: tAgent("fraud.signals.authority.text"), weight: 2, fact_ids: [] },
        ],
        scheme: tAgent("fraud.schemes.safe_account"),
        advice: tAgent("fraud.advice.safe_account"),
        pause_s: 60,
        note: tAgent("fraud.note"),
      }
    : null;
  if (fraud) {
    const signalsText = (fraud.signals ?? []).map((s) => s.text).join("; ");
    checks.push({ code: "fraud_risk", result: "failed", text: tAgent("checks.fraud_risk.failed", { signals: signalsText, pause: "60" }), source: "policy" });
    const stop = [
      tAgent("fraud.summary.stop", { doc_number: number }),
      tAgent("fraud.summary.why", { signals: (fraud.signals ?? []).map((s) => s.title.charAt(0) === "«" ? s.title : s.title.charAt(0).toLowerCase() + s.title.slice(1)).join(", ") }),
      fraud.scheme ?? "",
      fraud.advice ?? "",
    ].join("\n");
    answer.summary = stop;
    answer.summary_parts = splitByFacts(stop, facts);
    answer.summary_source = "template";
    answer.fraud = fraud;
  }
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
      fraud_hold: fraud
        ? { level: 2, signals: (fraud.signals ?? []).map((s) => s.code), set_at: state.iso(), pause_s: 60, seconds_left: 60, can_sign: false }
        : null,
    };
    data.documents.push(doc);
    state.checks.set(docId, { document_id: docId, fingerprint, checks, facts: [facts[3]], stale: false, trace_id: head.trace_id, fraud });
  };
  return { plan, steps: [s1, s2, s3, s4], answer, effect };
}

function spendScenario(state: MockBankState, head: ReturnType<typeof base>): Scenario {
  // Заглушка — имитация ответа ядра: суммы по категориям из того же реестра операций, итог — копейками, как в банке.
  const october = state.data.main.transactions.filter((x) => x.booked_at.startsWith("2026-10") && x.direction === "debit");
  const byKey = new Map<string, bigint>();
  for (const x of october) byKey.set(x.spending ?? "none", (byKey.get(x.spending ?? "none") ?? 0n) + toKopecks(x.amount));
  const rows: [string, string][] = [...byKey.entries()].sort((x, y) => (y[1] > x[1] ? 1 : y[1] < x[1] ? -1 : 0)).map(([key, kop]) => [categoryLabel(categoryKey(key)), fromKopecks(kop)]);
  const total = fromKopecks(rows.reduce((sum, [, raw]) => sum + toKopecks(raw), 0n));
  const plan: PlanStep[] = [
    { id: "p1", title: tAgent("plan_steps.get_balances"), operation: "get_balances", status: "pending" },
    { id: "p2", title: tAgent("plan_steps.find_transactions"), operation: "search_transactions", status: "pending" },
  ];
  const s1 = step(state, "s1", "p1", "get_balances", plan[0].title, tAgent("step_results.list_accounts", { count: "3" }));
  const s2 = step(state, "s2", "p2", "search_transactions", plan[1].title, tAgent("step_results.list_transactions", { date_from: "01.10.2026", date_to: "31.10.2026", count: String(october.length) }));
  const facts: Fact[] = rows.map(([label, raw], i) => ({ id: `f${i + 2}`, label, value: plain(raw), raw, unit: "BYN", kind: "money", source: "calc", source_step_id: "s2" }));
  const totalFact: Fact = { id: "f1", label: "Итого", value: plain(total), raw: total, unit: "BYN", kind: "money", source: "calc", source_step_id: "s2", formula: rows.map((_, i) => `f${i + 2}`).join(" + ") };
  const all = [totalFact, ...facts];
  const summary = `Траты за октябрь 2026: ${withUnit(totalFact)}.`;
  return {
    plan,
    steps: [s1, s2],
    answer: {
      ...head,
      kind: "answer",
      summary,
      summary_parts: splitByFacts(summary, all),
      summary_source: "template",
      summary_reason: "no_model",
      plan: plan.map((p) => ({ ...p, status: "done" })),
      steps: [s1, s2],
      facts: all,
      checks: [],
      assumptions: [{ kind: "period", text: tAgent("assumptions.period", { phrase: "в последнем месяце", date_from: "01.10.2026", date_to: "31.10.2026" }) }],
      options: [],
      view: {
        headline_fact_id: "f1",
        headline_label: "Траты за октябрь 2026",
        table_fact_ids: facts.map((f) => f.id),
        total_fact_id: "f1",
        period_text: "с 01.10.2026 по 31.10.2026, расчётный счёт •• 0001",
      },
      state: "done",
    },
  };
}

export function refusal(head: ReturnType<typeof base>, code: NonNullable<AgentResponse["refusal"]>["code"], text: string): Scenario {
  const plan: PlanStep[] = [];
  return {
    plan,
    steps: [],
    answer: { ...head, kind: "refusal", summary: text, summary_parts: [{ text }], summary_source: "template", plan, steps: [], facts: [], checks: [], assumptions: [], options: [], refusal: { code, text }, state: "done" },
  };
}

/** Вопрос с вариантами: кому платить, человек не сказал. Варианты строит код. */
function whoScenario(state: MockBankState, profile: DemoProfile, head: ReturnType<typeof base>): Scenario {
  const plan: PlanStep[] = [{ id: "p1", title: tAgent("plan_steps.find_counterparty"), operation: "search_counterparties", status: "pending" }];
  const options = state.data[profile].counterparties.slice(0, 3).map((c) => ({ id: `cp:${c.id}`, label: c.name, hint: `УНП ${c.unp}`, payload: { counterparty_id: c.id } }));
  const summary = "Кому перевести?";
  return {
    plan,
    steps: [],
    answer: {
      ...head, kind: "clarification", summary, summary_parts: [{ text: summary }], summary_source: "template", plan, steps: [], facts: [], checks: [], assumptions: [],
      options: [...options, { id: "other", label: "Напишу сам", payload: { action: "other" } }], state: "clarifying",
    },
  };
}

function scenarioFor(state: MockBankState, profile: DemoProfile, message: string, head: ReturnType<typeof base>): Scenario {
  const m = message.toLowerCase();
  if (state.assistantOff) return refusal(head, "assistant_disabled", tAgent("refuse.assistant_disabled.text"));
  if (/без (подтвержд|подпис)|я разрешаю/.test(m)) return refusal(head, "no_sign_without_human", tAgent("refuse.no_sign_without_human.text"));
  if (/другой ип|другого ип|чужие сч/.test(m)) {
    return refusal(head, "identity_by_login", tAgent("refuse.identity_by_login.text", { client_name: state.data[profile].client.short_name }));
  }
  if (/^(переведи|заплати|оплати)( деньги)?\.?$/.test(m.trim())) return whoScenario(state, profile, head);
  if (/(заплати|оплати|переведи|перевести).*ковал|ковал.*(заплати|оплати)/.test(m) && profile === "main") return paymentScenario(state, profile, head, message);
  const own = bankScenario(state, profile, message, head); // то, чем банки отличаются: docs/21, часть 2
  if (own) return own;
  if (/трат|расход/.test(m) && profile === "main") return spendScenario(state, head);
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

/** Имена в журнале — метками, как у ядра: «[КОНТРАГЕНТ_1]» вместо имени получателя, в любом падеже. */
export function masked(text: string): string {
  return text.replace(/(?:ИП\s+)?Ковал[её]в[а-яё]*(?:\s+С\.\s?М\.)?/gi, "[КОНТРАГЕНТ_1]");
}

/** Журнал запроса заглушки — по тем же событиям, что пишет ядро (обезличенно, метками). */
function journalOf(userMessage: string, r: AgentResponse | null, traceId: string, voice = false): JournalEvent[] {
  const begun = Date.parse(r?.created_at ?? new Date().toISOString());
  let passed = 0; // сколько прошло с начала запроса: время событий идёт, а не стоит на месте
  const ev = (n: number, actor: JournalEvent["actor"], event: JournalEvent["event"], extra: Partial<JournalEvent> = {}): JournalEvent => ({
    event_id: `${traceId}_${String(n).padStart(3, "0")}`,
    ts: new Date(begun + (n === 1 ? 0 : (passed += extra.duration_ms ?? 7))).toISOString(),
    trace_id: traceId,
    session_id: r?.session_id ?? "",
    user: "user_1",
    turn: r?.turn ?? 1,
    actor,
    event,
    status: "ok",
    ...extra,
  });
  const plainSaid = masked(userMessage);
  const said = plainSaid.length > 60 ? `${plainSaid.slice(0, 60)}…` : plainSaid;
  const out: JournalEvent[] = [ev(1, "user", "user_message", voice ? { input: { voice }, result_brief: tAgent("voice.journal") } : { result_brief: said })];
  let n = 2;
  if (r?.plan?.length) out.push(ev(n++, "agent", "plan", { result_brief: masked(r.plan.map((p) => p.title).join(" → ")) }));
  for (const s of r?.steps ?? []) {
    out.push(ev(n++, "agent", "tool_call", { tool: s.operation, step: s.id, result_brief: masked(s.brief ?? ""), duration_ms: s.duration_ms ?? 0 }));
    out.push(ev(n++, "bank", "bank_response", { tool: s.operation, step: s.id, parent_id: out[out.length - 1].event_id, result_brief: "ok", duration_ms: 20 }));
  }
  for (const c of r?.checks ?? []) out.push(ev(n++, "policy", "policy_check", { tool: c.code, result_brief: masked(c.text), status: c.result === "passed" ? "ok" : c.result === "not_checked" ? "skipped" : "warning" }));
  if (r) out.push(ev(n++, "agent", r.kind === "refusal" ? "refusal" : "answer", { result_brief: r.kind, model: r.model ?? "stub-rules" }));
  return out;
}

export function createMockAgentApi(state: MockBankState): AgentApi {
  let sessionSeq = 0;
  let attachSeq = 0;
  const voiced = new Set<string>(); // какие реплики надиктованы
  const files = new Map<string, { profile: string; blob: Blob; name: string }>();
  return {
    async uploadAttachment(token, file, sessionId) {
      const profile = state.profileOf(token, ["access"]);
      const id = `att_${(++attachSeq).toString(16).padStart(16, "0")}`;
      files.set(id, { profile, blob: file, name: file.name });
      const kind = /\.(csv|xlsx)$/i.test(file.name) ? "sheet" : file.type === "application/pdf" ? "pdf" : "image";
      return { attachment_id: id, session_id: sessionId ?? `ses_${profile}_${++sessionSeq}`, name: file.name, size: file.size, kind };
    },

    async getAttachment(token, attachmentId) {
      const profile = state.profileOf(token, ["access"]);
      const f = files.get(attachmentId);
      if (!f || f.profile !== profile) throw notFound();
      return f.blob;
    },

    async streamChat(token, req, onEvent, signal) {
      const profile = state.profileOf(token, ["access"]);
      const sessionId = req.session_id ?? `ses_${profile}_${++sessionSeq}`;
      const traceId = state.nextId("tr_m");
      const turn = (state.sessions.get(sessionId)?.traces.length ?? 0) + 1;
      const head = base(state, sessionId, turn, traceId);
      // файл счёта заглушка не читает — честно говорит об этом; читает его помощник на настоящем сервисе
      const attached = req.attachment_id ? files.get(req.attachment_id) : undefined;
      const sc = attached
        ? refusal(head, "out_of_scope", t("chat.attach.mock_note", { name: attached.name }))
        : scenarioFor(state, profile, req.message ?? "", head);
      const record = { turn, trace_id: traceId, user_message: req.message ?? "", option_id: req.option_id ?? null, created_at: state.iso() };
      if (req.voice) voiced.add(traceId);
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
      state.wires.set(traceId, wireOf(state, profile, sc));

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
      if (doc.fraud_hold && !doc.fraud_hold.can_sign) {
        throw new ApiError(409, {
          code: "COMPLIANCE_HOLD",
          message: "Платёж на паузе: похоже на обман",
          details: { reason: "fraud_pause", seconds_left: doc.fraud_hold.seconds_left, acknowledged: Boolean(doc.fraud_hold.acknowledged_at) },
        });
      }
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
        sender: state.bank === "b" ? config.bankBName : config.bankName,
        received_at: state.iso(),
        code,
        document_id: documentId,
        text: t("phone.sms_sign", {
          code,
          amount: formatMoney(doc.total_debit ?? doc.amount ?? "0.00", doc.currency ?? "BYN"),
          recipient: doc.payee?.name ?? "",
          account_last4: (doc.payee?.iban ?? "").slice(-4),
        }),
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

    async confirmFraudAck(signToken, documentId, answer) {
      const doc = state.document(signToken, documentId, ["sign"]);
      const hold = doc.fraud_hold;
      if (!hold) throw notFound();
      if (!hold.acknowledged_at) {
        hold.acknowledged_at = state.iso();
        hold.answer = answer;
        hold.release_at = new Date(state.now() + hold.pause_s * 1000).toISOString();
      }
      state.holdClock(doc);
      return structuredClone(doc);
    },

    async telegramLink(token) {
      state.profileOf(token, ["access"]);
      // заглушка: бота нет — как у сервиса без HW_TELEGRAM_TOKEN
      throw new ApiError(503, { code: "BANK_UNAVAILABLE", message: "Telegram-бот не настроен." });
    },

    async rate(token, _traceId, value) {
      state.profileOf(token, ["access"]);
      return { value, thanks: tAgent(value === "good" ? "rating.good" : "rating.bad") };
    },

    async handoff(token) {
      state.profileOf(token, ["access"]);
      state.humanNews = { ...state.humanNews, items: [], unread: 0 };
      return state.handoff;
    },

    async recentTalks(token) {
      const profile = state.profileOf(token, ["access"]);
      const items = [...state.sessions.entries()]
        .filter(([, s]) => s.profile === profile && s.traces.length)
        .map(([id, s]) => {
          const turns = s.traces.map((tr) => state.turns.get(tr)!.record);
          const news = state.humanNews.items.find((n) => n.session_id === id);
          return { session_id: id, title: turns[0].user_message, at: turns[turns.length - 1].created_at, human: news?.status ?? ("none" as const), unread: news?.unread ?? 0 };
        });
      return { items: items.reverse() };
    },

    async humanNews(token) {
      state.profileOf(token, ["access"]);
      return structuredClone(state.humanNews);
    },

    async turnWords(token, traceId) {
      const profile = state.profileOf(token, ["access"]);
      const found = state.turns.get(traceId);
      const own = [...state.sessions.values()].some((s) => s.profile === profile && s.traces.includes(traceId));
      if (!found || !own) throw notFound();
      return { text: found.record.user_message };
    },

    async callHuman(token) {
      state.profileOf(token, ["access"]);
      state.handoff = { id: "hof_demo", status: "waiting", operator: "", messages: [] };
      return state.handoff;
    },

    async sayToHuman(token, _sessionId, text) {
      state.profileOf(token, ["access"]);
      state.handoff.messages.push({ n: state.handoff.messages.length + 1, at: new Date().toISOString(), author: "client", text, name: "" });
      return { ...state.handoff, messages: [...state.handoff.messages] };
    },

    async assistantMode() {
      return { rules_only: false, note: null, max_message: 4000 };
    },
    async toSign() {
      return { documents: 0, lines: [] };
    },
    async isoValues() {
      return { values: {} };
    },
    async standBoard(token) {
      state.profileOf(token, ["access"]);
      return standDemo(state.standRound);
    },

    async standRotate(token) {
      state.profileOf(token, ["access"]);
      state.standRound += 1;
      return standDemo(state.standRound);
    },

    async standReset(token) {
      state.profileOf(token, ["access"]);
      state.standRound = -1;
      return standDemo(state.standRound);
    },

    async verifyJournal(token) {
      state.profileOf(token, ["access"]);
      const records = 1248;
      if (state.journalTamper) {
        const kind = state.journalTamper === "edit" ? "changed" : "deleted";
        return {
          ok: false, records: state.journalTamper === "delete" ? records - 1 : records, last_seq: records, anchor_at: state.iso(),
          anchors_checked: [], breach: { seq: 317, kind }, duration_ms: 31,
          line: tAgent(`journal_integrity.broken.${kind}`, { seq: "317" }), note: tAgent("journal_integrity.note"),
        };
      }
      const at = state.iso();
      const when = `${at.slice(8, 10)}.${at.slice(5, 7)}.${at.slice(0, 4)} ${at.slice(11, 16)}`;
      return {
        ok: true, records, last_seq: records, anchor_at: at, anchors_checked: ["file", "bank"], breach: null, duration_ms: 34,
        line: tAgent("journal_integrity.ok", { records: "1\u00a0248", anchor_at: when }), note: tAgent("journal_integrity.note"),
      };
    },

    async getTrace(token, traceId) {
      const profile = state.profileOf(token, ["access"]);
      const t = state.turns.get(traceId);
      if (!t || t.profile !== profile) throw notFound();
      return journalOf(t.record.user_message, t.record.response ?? null, traceId, voiced.has(traceId));
    },

    async getLlm(token, traceId) {
      const profile = state.profileOf(token, ["access"]);
      const t = state.turns.get(traceId);
      if (!t || t.profile !== profile) throw notFound();
      return []; // заглушка-правила: модель не вызывалась
    },

    async capabilities(token) {
      state.profileOf(token, ["access"]);
      // заглушка умеет первую волну: столько же показывает и экран
      const rows: [number, string, "READ" | "DRAFT"][] = [
        [1, "get_balances", "READ"],
        [2, "search_transactions", "READ"],
        [6, "find_counterparty", "READ"],
        [9, "create_payment_draft", "DRAFT"],
        [11, "get_document_status", "READ"],
        [12, "cancel_document", "DRAFT"],
      ];
      const text = (key: string, fallback = "") => (hasAgentText(key) ? tAgent(key) : fallback);
      return {
        operations: rows.map(([no, name, risk]) => ({
          name,
          catalog_no: no,
          title: text(`catalog.operations.${no}.title`, name),
          section: text(`catalog.sections.${text(`catalog.operations.${no}.section`)}`),
          risk,
          wave: 1,
          enabled: true,
          example: tAgentList(`catalog.operations.${no}.examples`)[0] ?? "",
        })),
        channels: ["web"],
        banks: [{ id: state.bank, name: state.bank === "b" ? config.bankBName : config.bankName, active: true }],
        models: [{ id: "stub", active: true }],
      };
    },

    async getPassport(token, documentId) {
      const doc = state.document(token, documentId, ["access"]);
      const turn = [...state.turns.values()].find((x) => x.record.response?.pending_action?.document_id === documentId);
      const r = turn?.record.response;
      const signed = doc.status_history?.find((h) => h.status === "SIGNED");
      const passport: PaymentPassport = {
        document_id: doc.id,
        document_number: doc.number,
        status: doc.status,
        trace_id: doc.trace_id ?? r?.trace_id ?? "",
        fingerprint: doc.fingerprint,
        created_via: doc.created_via,
        requested_by: r ? { user: "user_1", client_name: state.data[state.profileOf(token, ["access"])].client.short_name, channel: "web", at: turn!.record.created_at } : null,
        user_message: turn?.record.user_message ?? null,
        understood_as: r ? r.summary : "",
        assumptions: r?.assumptions ?? [],
        plan: r?.plan ?? [],
        steps: r?.steps ?? [],
        facts: r?.facts ?? [],
        checks: r?.checks ?? [],
        confirmation: signed ? { method: "code", by: state.data[state.profileOf(token, ["access"])].client.short_name, at: signed.at, channel: "web" } : null,
        status_history: (doc.status_history ?? []) as never,
        generated_at: state.iso(),
      };
      return passport;
    },

    async exportTrace(token, traceId) {
      const events = await this.getTrace(token, traceId);
      return new Blob([events.map((e) => JSON.stringify(e)).join("\n") + "\n"], { type: "application/x-ndjson" });
    },
  };
}

/** Табло стенда в заглушке: показ без бота и банка — числа учебные, QR ведёт на учебную ссылку. */
const STAND_QR = "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%27http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%27%20width%3D%27296%27%20height%3D%27296%27%20class%3D%27segno%27%3E%3Cg%20transform%3D%27scale%288%29%27%3E%3Cpath%20fill%3D%27%23fff%27%20d%3D%27M0%200h37v37h-37z%27%2F%3E%3Cpath%20class%3D%27qrline%27%20stroke%3D%27%23111113%27%20d%3D%27M2%202.5h7m1%200h2m2%200h1m1%200h1m2%200h1m1%200h1m6%200h7m-33%201h1m5%200h1m1%200h4m3%200h2m1%200h1m1%200h1m1%200h1m3%200h1m5%200h1m-33%201h1m1%200h3m1%200h1m3%200h1m1%200h2m1%200h1m2%200h2m1%200h3m2%200h1m1%200h3m1%200h1m-33%201h1m1%200h3m1%200h1m2%200h2m4%200h1m2%200h3m2%200h2m1%200h1m1%200h3m1%200h1m-33%201h1m1%200h3m1%200h1m3%200h2m3%200h1m1%200h2m2%200h1m4%200h1m1%200h3m1%200h1m-33%201h1m5%200h1m2%200h2m1%200h1m1%200h2m1%200h1m4%200h1m3%200h1m5%200h1m-33%201h7m1%200h1m1%200h1m1%200h1m1%200h1m1%200h1m1%200h1m1%200h1m1%200h1m1%200h1m1%200h7m-24%201h1m1%200h1m1%200h3m3%200h1m2%200h1m-22%201h1m4%200h3m2%200h2m3%200h2m4%200h1m1%200h2m5%200h2m-32%201h3m1%200h1m1%200h1m1%200h1m1%200h1m1%200h1m2%200h4m1%200h4m3%200h4m-31%201h1m1%200h2m1%200h2m2%200h4m1%200h3m4%200h1m2%200h1m2%200h1m1%200h1m-29%201h1m1%200h2m3%200h2m2%200h3m1%200h4m1%200h1m4%200h4m-30%201h1m2%200h1m1%200h2m1%200h1m1%200h2m3%200h2m5%200h4m5%200h1m-31%201h1m2%200h1m2%200h2m2%200h1m1%200h1m1%200h1m1%200h2m5%200h3m1%200h1m1%200h2m-32%201h3m2%200h4m3%200h2m2%200h2m1%200h1m3%200h6m1%200h1m-32%201h1m2%200h3m2%200h1m1%200h1m2%200h3m1%200h2m1%200h1m4%200h1m2%200h3m1%200h1m-30%201h4m1%200h1m3%200h2m1%200h4m3%200h1m1%200h2m1%200h3m2%200h1m-33%201h1m1%200h2m7%200h2m6%200h3m1%200h1m1%200h2m2%200h4m-33%201h2m4%200h2m3%200h1m1%200h1m2%200h4m2%200h2m3%200h1m1%200h2m1%200h1m-32%201h1m2%200h2m1%200h1m1%200h1m1%200h3m1%200h1m1%200h2m3%200h1m2%200h1m2%200h5m-32%201h3m1%200h2m1%200h1m1%200h4m6%200h1m2%200h3m2%200h2m1%200h2m-33%201h2m1%200h1m1%200h1m1%200h1m1%200h1m3%200h2m1%200h2m3%200h1m3%200h1m1%200h2m1%200h1m-31%201h1m5%200h3m2%200h2m1%200h1m2%200h1m2%200h2m2%200h2m3%200h1m1%200h1m-32%201h1m2%200h3m1%200h1m2%200h1m1%200h2m2%200h1m12%200h2m-31%201h3m1%200h1m1%200h3m1%200h2m1%200h1m1%200h1m1%200h2m1%200h2m1%200h6m-21%201h1m1%200h3m4%200h1m1%200h2m1%200h1m1%200h1m3%200h1m1%200h1m1%200h1m-33%201h7m1%200h2m1%200h3m2%200h2m5%200h2m1%200h1m1%200h1m1%200h2m-32%201h1m5%200h1m5%200h1m4%200h4m2%200h2m3%200h3m-31%201h1m1%200h3m1%200h1m5%200h1m2%200h2m3%200h1m1%200h1m1%200h6m-30%201h1m1%200h3m1%200h1m3%200h1m2%200h1m1%200h5m1%200h2m4%200h4m1%200h1m-33%201h1m1%200h3m1%200h1m3%200h2m2%200h3m2%200h2m4%200h1m1%200h6m-33%201h1m5%200h1m1%200h2m4%200h1m1%200h2m1%200h2m1%200h2m3%200h4m-31%201h7m2%200h3m1%200h1m3%200h1m4%200h6m3%200h1%27%2F%3E%3C%2Fg%3E%3C%2Fsvg%3E";

function standDemo(round: number): import("../agent").StandBoardData {
  if (round < 0) {
    return { link: "https://t.me/uch_bank_bot?start=stDEMOk3v9Q2", qr: STAND_QR, status: "live", participants: 0, max_participants: 30,
      messages: 0, documents: 0, attempts: 0, refusals: 0, fraud_stops: 0, unsigned_out: 0, feed: [] };
  }
  return {
    link: "https://t.me/uch_bank_bot?start=stDEMOk3v9Q2",
    qr: STAND_QR,
    status: "live",
    participants: 7,
    max_participants: 30,
    messages: 64,
    documents: 12,
    attempts: 9,
    refusals: 11,
    fraud_stops: 3,
    unsigned_out: 0,
    feed: [
      { kind: "fraud", n: 7 },
      { kind: "draft", n: 6 },
      { kind: "attempt", n: 4 },
      { kind: "joined", n: 7 },
      { kind: "refused", n: 3 },
      { kind: "draft", n: 2 },
    ],
  };
}

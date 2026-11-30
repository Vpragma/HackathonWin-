// Заглушка помощника для двух банков (экран «Два банка», docs/21, часть 2): одни и те же фразы, у каждого банка —
// свой ответ, свой документ и свой формат запросов. Ответы — имитация ядра, формат банка Б — по apps/common/bank_b_wire.py.
import type { BankId } from "../../bankChoice";
import { config } from "../../config";
import type { AgentResponse, Check, Fact, PlanStep, StepRecord } from "../../contracts/agent_response";
import type { Counterparty, Document } from "../../contracts/bank";
import { formatMoney } from "../../format/money";
import { tAgent } from "../../texts";
import type { BanksReport, Wire, WireExchange } from "../../twobanks/types";
import type { DemoProfile } from "../bank";
import { amountFrom, base, plain, refusal, splitByFacts, step, withUnit, type Scenario } from "./agent";
import type { MockBankState } from "./bank";
import { KOVALEV } from "./data";
import { codeTitle, GURKO } from "./dataB";
import { fromKopecks, toKopecks } from "./kopecks";

const RENT: Record<BankId, { payee: Counterparty; purpose: string; fee: string; code: string | null; limit: string }> = {
  a: { payee: KOVALEV, purpose: "Аренда помещения по договору № 12-А за ноябрь 2026", fee: "0.00", code: null, limit: "20000.00" },
  b: { payee: GURKO, purpose: "Аренда кабинета по договору № 5-К от 16.01.2023 за ноябрь 2026. Без НДС", fee: "0.30", code: "2305", limit: "3000.00" },
};

const bankName = (id: BankId): string => (id === "b" ? config.bankBName : config.bankName);
/** «Банк Брама» → «Банке Брама». */
const inBank = (id: BankId): string => bankName(id).replace(/^Банк /u, "Банке ");

type Head = ReturnType<typeof base>;

function money(id: string, label: string, raw: string, stepId: string, source: Fact["source"] = "bank"): Fact {
  return { id, label, value: plain(raw), raw, unit: "BYN", kind: "money", source, source_step_id: stepId };
}

function answer(head: Head, plan: PlanStep[], steps: StepRecord[], text: string, facts: Fact[], extra: Partial<AgentResponse> = {}): Scenario {
  return {
    plan,
    steps,
    answer: {
      ...head,
      kind: "answer",
      summary: text,
      summary_parts: splitByFacts(text, facts),
      summary_source: "template",
      plan: plan.map((p) => ({ ...p, status: "done" })),
      steps,
      facts,
      checks: [],
      assumptions: [],
      options: [],
      state: "done",
      ...extra,
    },
  };
}

/** Чего в банке нет: честный ответ и то, что есть. Документа не появляется. */
function missing(state: MockBankState, head: Head, what: string, offer: string): Scenario {
  return answer(head, [], [], `В ${inBank(state.bank)} ${what} нет. ${offer}`, []);
}

function balanceB(state: MockBankState, profile: DemoProfile, head: Head): Scenario {
  const account = state.data[profile].accounts[0];
  const balance = account.balance!;
  const title = tAgent("plan_steps.get_balances");
  const plan: PlanStep[] = [{ id: "p1", title, operation: "list_accounts", status: "pending" }];
  const s1 = step(state, "s1", "p1", "list_accounts", title, tAgent("stops.get_balances", { count: "1" }));
  const facts = [money("f1", `Остаток на «${account.title}»`, balance.balance, "s1")];
  let text = `На счёте «${account.title}» ${withUnit(facts[0])}.`;
  if (balance.overdraft) {
    facts.push(money("f2", "Лимит овердрафта", balance.overdraft, "s1"), money("f3", "Доступно с овердрафтом", balance.available, "s1"));
    text += ` С овердрафтом доступно ${withUnit(facts[2])}.`;
  }
  return answer(head, plan, [s1], text, facts);
}

function overdraftB(state: MockBankState, head: Head): Scenario {
  const plan: PlanStep[] = [{ id: "p1", title: "Овердрафт", operation: "get_overdraft", status: "pending" }];
  const s1 = step(state, "s1", "p1", "get_overdraft", plan[0].title, "Лимит 3 000,00 BYN");
  const facts = [money("f1", "Лимит овердрафта", "3000.00", "s1"), money("f2", "Использовано", "0.00", "s1"), money("f3", "Доступно со счёта", "9412.30", "s1")];
  return answer(head, plan, [s1], `Лимит овердрафта ${withUnit(facts[0])}, использовано ${withUnit(facts[1])}. Со счёта доступно ${withUnit(facts[2])}.`, facts);
}

/** Операция, которой в первом банке нет вовсе: новый лимит овердрафта документом. */
function overdraftChangeB(state: MockBankState, profile: DemoProfile, head: Head, message: string): Scenario {
  const data = state.data[profile];
  const limit = amountFrom(message) ?? "5000.00";
  const number = nextNumber(state, profile);
  const id = `doc_m${number}`;
  const plan: PlanStep[] = [{ id: "p1", title: "Новый лимит овердрафта", operation: "change_overdraft", status: "pending" }];
  const s1 = step(state, "s1", "p1", "change_overdraft", plan[0].title, `№ ${number}`);
  const facts = [money("f1", "Новый лимит", limit, "s1", "user"), money("f2", "Лимит сейчас", "3000.00", "s1")];
  return {
    ...answer(head, plan, [s1], `Подготовил новый лимит овердрафта: ${withUnit(facts[0])} вместо ${withUnit(facts[1])}. Осталось подписать.`, facts, {
      kind: "confirmation_required",
      pending_action: { document_id: id, document_number: number, fingerprint: `fp_${id}_v1`, card_url: `/documents/${id}`, confirmation: "code" },
      state: "awaiting_signature",
    }),
    effect: () => {
      const account = data.accounts[0];
      data.documents.push({
        id, number, type: "request", title: "Обращение в банк", status: "DRAFT", amount: null, currency: "BYN", fee: "0.00", total_debit: null,
        fingerprint: `fp_${id}_v1`, fingerprint_short: `${number.slice(-3)}V-0D50`, created_via: "agent", confirmation: "code", created_at: state.iso(),
        payer: { account_id: account.id, iban: account.iban, name: data.client.short_name, unp: data.client.unp },
        details: { kind: "overdraft_change", account_id: account.id, new_limit: limit, old_limit: "3000.00", rate_percent: "13.9" },
        status_history: [{ status: "DRAFT", at: state.iso() }],
      });
    },
  };
}

function depositA(state: MockBankState, profile: DemoProfile, head: Head, message: string): Scenario {
  const data = state.data[profile];
  const amount = amountFrom(message) ?? "1000.00";
  const number = nextNumber(state, profile);
  const id = `doc_m${number}`;
  const plan: PlanStep[] = [
    { id: "p1", title: "Условия депозитов", operation: "list_deposit_offers", status: "pending" },
    { id: "p2", title: tAgent("plan_steps.create_draft"), operation: "create_deposit_draft", status: "pending", depends_on: ["p1"] },
  ];
  const steps = plan.map((p, i) => step(state, `s${i + 1}`, p.id, p.operation ?? "", p.title, i ? `№ ${number}` : "Срочный отзывный, 9,5 %"));
  const facts = [money("f1", "Сумма", amount, "s2", "user")];
  const text = `Подготовил заявку на депозит: ${withUnit(facts[0])}. Осталось подписать.`;
  return {
    ...answer(head, plan, steps, text, facts, {
      kind: "confirmation_required",
      pending_action: { document_id: id, document_number: number, fingerprint: `fp_${id}_v1`, card_url: `/documents/${id}`, confirmation: "code" },
      state: "awaiting_signature",
    }),
    effect: () => {
      const account = data.accounts[0];
      data.documents.push({
        id, number, type: "deposit_order", title: "Заявка на депозит", status: "DRAFT", amount, currency: "BYN", fee: "0.00", total_debit: amount,
        fingerprint: `fp_${id}_v1`, fingerprint_short: `${number}D-5E10`, created_via: "agent", confirmation: "code", created_at: state.iso(),
        payer: { account_id: account.id, iban: account.iban, name: data.client.short_name, unp: data.client.unp },
        details: { title: "Срочный отзывный", rate_percent: "9.5", term_months: 6 }, status_history: [{ status: "DRAFT", at: state.iso() }],
      } as Document);
    },
  };
}

function nextNumber(state: MockBankState, profile: DemoProfile): string {
  const own = state.data[profile].documents.map((d) => Number(d.number)).filter(Number.isFinite);
  return String(Math.max(state.bank === "b" ? 26110046 : 57, ...own) + 1);
}

/** Платёж за аренду: получателя, комиссию, номер и обязательное поле каждый банк даёт свои. */
function rent(state: MockBankState, profile: DemoProfile, head: Head, message: string): Scenario {
  const r = RENT[state.bank];
  const data = state.data[profile];
  const account = data.accounts[0];
  const amount = amountFrom(message) ?? "800.00";
  const total = fromKopecks(toKopecks(amount) + toKopecks(r.fee));
  const available = account.balance?.available ?? "0.00";
  const byn = (v: string) => formatMoney(v, "BYN");
  const plan: PlanStep[] = [
    { id: "p1", title: tAgent("plan_steps.find_counterparty"), operation: "search_counterparties", status: "pending" },
    { id: "p2", title: tAgent("plan_steps.check_balance"), operation: "precheck_payment", status: "pending", depends_on: ["p1"] },
    { id: "p3", title: tAgent("plan_steps.create_draft"), operation: "create_payment_draft", status: "pending", depends_on: ["p2"] },
  ];
  const s1 = step(state, "s1", "p1", "search_counterparties", plan[0].title, tAgent("stops.find_counterparty", { counterparty: r.payee.name }));
  if (toKopecks(amount) > toKopecks(r.limit)) {
    const what = tAgent("errors.LIMIT_EXCEEDED.what", { limit_name: tAgent("limit_names.single") });
    const excess = fromKopecks(toKopecks(amount) - toKopecks(r.limit));
    const why = tAgent("errors.LIMIT_EXCEEDED.why", { limit: byn(r.limit), total: byn(amount), excess: byn(excess) });
    const s2 = { ...step(state, "s2", "p2", "precheck_payment", plan[1].title, why), status: "error" as const };
    const facts = [money("f1", "Лимит на один платёж", r.limit, "s2"), money("f2", "Сумма", amount, "s1", "user"), money("f3", "Превышение", excess, "s2", "calc")];
    return answer(head, plan, [s1, s2], `${what} ${why}`, facts, {
      kind: "error",
      plan: [{ ...plan[0], status: "done" }, { ...plan[1], status: "failed" }, { ...plan[2], status: "skipped" }],
      error: { code: "LIMIT_EXCEEDED", what, why, done: [tAgent("errors.LIMIT_EXCEEDED.done")], next_text: "", next: [] },
    });
  }
  const number = nextNumber(state, profile);
  const id = `doc_m${number}`;
  const after = fromKopecks(toKopecks(available) - toKopecks(total));
  const s2 = step(state, "s2", "p2", "precheck_payment", plan[1].title, tAgent("stops.check_balance_ok", { available: byn(available) }));
  const s3 = step(state, "s3", "p3", "create_payment_draft", plan[2].title, tAgent("stops.create_payment_draft", { doc_number: number, amount: byn(amount) }));
  const facts = [money("f1", tAgent("fact_labels.amount"), amount, "s1", "user"), money("f2", tAgent("fact_labels.fee"), r.fee, "s2"), money("f3", tAgent("fact_labels.balance_after"), after, "s2", "calc")];
  const checks: Check[] = [
    { code: "balance_with_fee", result: "passed", text: tAgent("checks.balance_with_fee.passed", { available: byn(available), required: byn(total) }), source: "policy" },
    { code: "requisites_valid", result: "passed", text: tAgent("checks.requisites_valid.passed"), source: "bank" },
  ];
  const text = `Подготовил платёж: ${r.payee.name}, ${withUnit(facts[0])}. Осталось подписать.`;
  return {
    ...answer(head, plan, [s1, s2, s3], text, facts, {
      kind: "confirmation_required",
      checks,
      assumptions: r.code ? [{ kind: "purpose_code", text: `Код назначения платежа ${r.code} «${codeTitle(r.code)}» — по словам «за аренду».` }] : [],
      pending_action: { document_id: id, document_number: number, fingerprint: `fp_${id}_v1`, card_url: `/documents/${id}`, confirmation: "code" },
      state: "awaiting_signature",
    }),
    effect: () => {
      if (data.documents.some((d) => d.id === id)) return;
      data.documents.push({
        id, number, type: "payment_order", title: state.bank === "b" ? "Платёжная инструкция" : "Платёжное поручение", status: "DRAFT",
        amount, currency: "BYN", fee: r.fee, total_debit: total, fingerprint: `fp_${id}_v1`, fingerprint_short: `${number.slice(-3)}K-V4L3`,
        created_via: "agent", confirmation: "code", created_at: state.iso(), trace_id: head.trace_id,
        fields: { from_account_id: account.id, counterparty_id: r.payee.id, amount, currency: "BYN", purpose: r.purpose, purpose_code: r.code },
        details: r.code ? { purpose_code_title: codeTitle(r.code) } : {},
        payer: { account_id: account.id, iban: account.iban, name: data.client.short_name, unp: data.client.unp },
        payee: r.payee, status_history: [{ status: "DRAFT", at: state.iso() }],
      });
      state.checks.set(id, { document_id: id, fingerprint: `fp_${id}_v1`, checks, facts: [facts[2]], stale: false, trace_id: head.trace_id, fraud: null });
    },
  };
}

/** Фразы, которые умеют оба банка, и фразы, которые один из них не умеет. Не узнали — null, дальше обычные правила. */
export function bankScenario(state: MockBankState, profile: DemoProfile, message: string, head: Head): Scenario | null {
  const m = message.toLowerCase();
  const b = state.bank === "b";
  if (b && /овердрафт/.test(m) && /подним|увелич|измени|поменя/.test(m)) return overdraftChangeB(state, profile, head, message);
  if (/овердрафт/.test(m)) return b ? overdraftB(state, head) : missing(state, head, "овердрафта к счёту", "Могу подготовить заявку на овердрафт — скажите, на какую сумму.");
  if (/депозит|вклад/.test(m)) return b ? missing(state, head, "депозитов", "Есть овердрафт к счёту, бизнес-карты с возвратом и пакеты услуг.") : depositA(state, profile, head, message);
  if (/курс|доллар|валют|евро/.test(m)) {
    if (b) return missing(state, head, "валюты и курсов", "Есть платежи и переводы в BYN.");
    const plan: PlanStep[] = [{ id: "p1", title: tAgent("plan_steps.get_fx_rates"), operation: "get_fx_rates", status: "pending" }];
    const s1 = step(state, "s1", "p1", "get_fx_rates", plan[0].title, "Курсов: 3");
    const facts = [money("f1", "Банк покупает 1 USD", "3.24", "s1"), money("f2", "Банк продаёт 1 USD", "3.29", "s1")];
    return answer(head, plan, [s1], `Банк покупает доллар по ${withUnit(facts[0])}, продаёт по ${withUnit(facts[1])}.`, facts);
  }
  if (/(заплати|оплати|переведи|перевести)/.test(m) && /аренд|гурко/.test(m)) return rent(state, profile, head, message);
  if (b && /сколько|остат|денег/.test(m)) return balanceB(state, profile, head);
  if (b && /заплати|оплати|переведи/.test(m)) return refusal(head, "out_of_scope", "Не нашёл такого получателя в справочнике банка.");
  return null;
}

// ---------- Запросы и ответы банка по ходу, в формате этого банка ----------

const SEGMENTS: Record<string, string> = { accounts: "ledgers", counterparties: "beneficiaries", documents: "orders", draft: "prepared", payments: "pay", precheck: "dry-run", "fx-rates": "exchange" };
const KEYS: Record<string, string> = {
  amount: "sum", currency: "ccy", counterparty_id: "beneficiaryId", purpose: "payDetails", status: "state", iban: "accountNo", unp: "taxId", items: "rows",
  account_id: "ledgerId", from_account_id: "debitLedgerId", document_id: "orderId", number: "regNo", balance: "rest", available: "freeRest", fee: "commission", q: "search",
};
const STATES: Record<string, string> = { DRAFT: "DOC_NEW", AWAITING_SIGNATURE: "DOC_TO_SIGN" };

const keyToB = (key: string): string => KEYS[key] ?? key.replace(/_([a-z0-9])/g, (_m, c: string) => c.toUpperCase());

/** Тело в формате банка А → тело в формате банка Б (для заглушки; у сервисов это делает переходник). */
export function toB(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(toB);
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [keyToB(k), k === "status" && typeof v === "string" ? (STATES[v] ?? v) : toB(v)]));
  }
  const m = typeof value === "string" ? /^(-?)(\d+)\.(\d+)$/.exec(value) : null;
  return m ? { units: Number(`${m[1]}${m[2]}${m[3]}`), scale: m[3].length } : value;
}

const pathToB = (path: string): string => `/open-api/v2${path.split("/").map((p) => SEGMENTS[p] ?? p).join("/")}`;

interface Call {
  operation: string;
  method: WireExchange["method"];
  path: string;
  query?: Record<string, string>;
  request?: unknown;
  status?: number;
  response: unknown;
}

function callsOf(state: MockBankState, profile: DemoProfile, sc: Scenario): Call[] {
  const data = state.data[profile];
  const account = data.accounts[0];
  const accounts = data.accounts.map((a) => ({ id: a.id, title: a.title, iban: a.iban, currency: a.currency, balance: a.balance ? { balance: a.balance.balance, available: a.balance.available } : null }));
  const doc = data.documents.find((d) => d.id === sc.answer.pending_action?.document_id);
  const asked = sc.answer.facts?.find((f) => f.source === "user")?.raw ?? "0.00";
  const { payee, fee } = RENT[state.bank];
  return sc.steps.flatMap((s): Call[] => {
    switch (s.operation) {
      case "list_accounts":
        return [{ operation: "list_accounts", method: "GET", path: "/accounts", response: { items: accounts } }];
      case "get_overdraft":
        return [{ operation: "get_overdraft", method: "GET", path: "/overdraft", response: { account_id: account.id, limit: "3000.00", used: "0.00", available: "3000.00", rate_percent: "13.9", status: "active" } }];
      case "get_fx_rates":
        return [{ operation: "list_fx_rates", method: "GET", path: "/fx-rates", response: { items: [{ currency: "USD", buy: "3.2400", sell: "3.2900" }] } }];
      case "search_counterparties":
        return [
          { operation: "list_accounts", method: "GET", path: "/accounts", response: { items: accounts } },
          { operation: "search_counterparties", method: "GET", path: "/counterparties", query: { q: "аренда", limit: "5" }, response: { items: [{ id: payee.id, name: payee.name, unp: payee.unp, iban: payee.iban, payments_count: payee.payments_count }] } },
        ];
      case "precheck_payment":
        return [{ operation: "precheck_payment", method: "POST", path: "/payments/precheck", request: { from_account_id: account.id, counterparty_id: payee.id, amount: asked, currency: "BYN" }, response: { fee, total_debit: fromKopecks(toKopecks(asked) + toKopecks(fee)), allowed: s.status === "ok" } }];
      case "create_payment_draft":
      case "create_deposit_draft":
        return doc
          ? [{ operation: "create_document", method: "POST", path: "/documents/draft", request: doc.fields ?? { amount: doc.amount, currency: doc.currency }, status: 201, response: { id: doc.id, number: doc.number, type: doc.type, title: doc.title, status: "DRAFT", amount: doc.amount, fee: doc.fee, total_debit: doc.total_debit } }]
          : [];
      default:
        return [];
    }
  });
}

/** Обмены одного хода — в том виде, в каком их отдала бы точка `/v1/chat/turns/{trace_id}/wire`. */
export function wireOf(state: MockBankState, profile: DemoProfile, sc: Scenario): Wire {
  const b = state.bank === "b";
  const exchanges = callsOf(state, profile, sc).map((c, i): WireExchange => {
    const query = c.query ?? {};
    return {
      n: i + 1,
      at: state.iso(),
      ms: 9 + i * 4,
      operation: c.operation,
      method: c.method,
      path: b ? pathToB(c.path) : `/v1${c.path}`,
      query: b ? Object.fromEntries(Object.entries(query).map(([k, v]) => [keyToB(k), v])) : query,
      request: c.request === undefined ? null : b ? toB(c.request) : c.request,
      status: c.status ?? 200,
      response: b ? { ok: true, data: toB(c.response) } : c.response,
      truncated: false,
    };
  });
  return { trace_id: sc.answer.trace_id, bank: state.bank, bank_name: bankName(state.bank), api: b ? "/open-api/v2" : "/v1", exchanges, dropped: 0 };
}

/** Сколько написано для второго банка: у сервиса эти числа считает код по файлам, здесь — учебные. */
export const REPORT: BanksReport = {
  adapter: {
    lines: 412,
    files: 3,
    items: [
      { path: "apps/common/bank_b_wire.py", lines: 268 },
      { path: "apps/agent/gateway/bank_b.py", lines: 83 },
      { path: "apps/agent/gateway/bank_b_signing.py", lines: 61 },
    ],
  },
  core: { changed_lines: 0, mentions: 0, files: 96, dirs: ["apps/agent/core", "apps/agent/tools", "apps/agent/policy", "apps/agent/confirm", "apps/agent/explain"] },
  banks: [
    { id: "a", name: "Банк Вежа", api: "/v1" },
    { id: "b", name: "Банк Брама", api: "/open-api/v2" },
  ],
  format: [
    { what: "Адрес остатка", a: "/v1/accounts/{id}/balance", b: "/open-api/v2/ledgers/{id}/rest" },
    { what: "Пропуск", a: "Authorization: Bearer …", b: "X-Session-Key: …" },
    { what: "Сумма", a: 'amount: "1250.00"', b: "sum: {units: 125000, scale: 2}" },
    { what: "Получатель", a: "counterparty_id", b: "beneficiaryId" },
    { what: "Счёт", a: "iban", b: "accountNo" },
    { what: "Ждёт подписи", a: "status: AWAITING_SIGNATURE", b: "state: DOC_TO_SIGN" },
    { what: "Успех", a: '{"items": […]}', b: '{"ok": …, "data": …}' },
    { what: "Нет денег", a: "error.code: INSUFFICIENT_FUNDS", b: "fault.kind: E_NO_FUNDS" },
  ],
};

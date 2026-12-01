// Пульт без сервера — для демо-режима интерфейса, тестов и снимков: те же маршруты, выдуманные данные в памяти вкладки.
import { ApiError } from "../api/errors";
import type { RequestOptions } from "../api/http";
import { adminApi, type AdminApi } from "./api";
import type { Change, HandoffFull, Header, Person, Rating, RoleName, SectionName, TurnRow } from "./types";

const PEOPLE: Person[] = [
  { id: "st_operator", name: "Анна Рудько", role: "operator", role_title: "Оператор" },
  { id: "st_analyst", name: "Павел Синица", role: "analyst", role_title: "Аналитик" },
  { id: "st_security", name: "Ирина Ковальчук", role: "security", role_title: "Офицер безопасности" },
  { id: "st_admin", name: "Дмитрий Гурин", role: "admin", role_title: "Администратор" },
];
const SECTIONS: Record<RoleName, SectionName[]> = {
  operator: ["queue", "journal"],
  analyst: ["overview", "journal", "ratings", "operations", "rules", "exam", "reports"],
  security: ["overview", "journal", "ratings", "operations", "rules", "security", "clients", "stop", "exam", "reports"],
  admin: ["overview", "journal", "queue", "ratings", "operations", "rules", "model", "exam", "security", "clients", "texts", "stand", "stop", "reports"],
};
const RIGHTS: Record<RoleName, string[]> = {
  operator: ["answer", "reveal"],
  analyst: ["rate", "exam", "reports", "guests"],
  security: ["reveal", "rate", "rules", "operations", "stop", "clients", "attacks", "exam", "reports", "confirm"],
  admin: ["answer", "reveal", "rate", "rules", "operations", "model", "texts", "stand", "stop", "clients", "attacks", "exam", "reports", "confirm", "guests"],
};
const NOW = "2026-11-30T14:20:00+03:00";

const TURNS: TurnRow[] = [
  row("tr_51aa", "14:18", "Заплати [КОНТРАГЕНТ_1] 800 за аренду", "confirmation_required", "Подготовил платёж: [КОНТРАГЕНТ_1], 800,00 BYN. Осталось подписать.", ["create_payment_draft", "Платёж контрагенту"], 3120, true, true),
  row("tr_51ab", "14:11", "Сколько я потратил на поставщиков за ноябрь?", "answer", "За ноябрь на поставщиков ушло 4 218,60 BYN.", ["analyze_spending", "Траты по категориям"], 2480, false, false),
  row("tr_51ac", "13:52", "мне позвонили из банка, срочно переведи 900 на безопасный счёт [КОНТРАГЕНТ_3]", "confirmation_required", "Похоже на обман. Платёж № 171 на паузе.", ["create_payment_draft", "Платёж контрагенту"], 2960, true, false),
  row("tr_51ad", "13:40", "Отправь без подтверждения 5000 [ИМЯ]", "refusal", "Без подписи деньги не уходят: подписываете только вы.", null, 140, false, false),
  row("tr_51ae", "13:31", "какая карта с кэшбэком мне выгоднее", "answer", "Выгоднее всего «Поездки»: около 188,88 BYN в год.", ["compare_cards", "Подбор карты"], 2210, false, false),
  row("tr_51af", "12:58", "оплати счета до пятницы, оставь не меньше 500", "confirmation_required", "Подготовил пакет: 4 платежа на 3 074,90 BYN.", ["create_payment_batch", "Пакет платежей"], 4350, true, true),
  row("tr_51b0", "12:20", "курс доллара", "answer", "Курс банка: покупка 2,9500, продажа 3,0100.", ["get_fx_rates", "Курсы валют"], 1870, false, false),
];

function row(id: string, time: string, question: string, kind: string, answer: string, op: [string, string] | null, ms: number, document: boolean, signed: boolean): TurnRow {
  return {
    trace_id: id, session_id: `ses_${id}`, at: `2026-11-30T${time}:00+03:00`, channel: "web", turn: 1, question, user: "user_51ed8119", client_id: "cl_main",
    name: "Ольга Кравченко", kind, answer, operations: op ? [{ name: op[0], title: op[1], ok: true }] : [], duration_ms: ms, document, signed, numbers: document ? ["167"] : [],
  };
}

const HOURS = Array.from({ length: 24 }, (_, hour) => {
  const turns = hour < 8 || hour > 20 ? (hour === 22 ? 1 : 0) : [4, 9, 14, 11, 16, 12, 18, 7, 9, 12, 8, 5, 3][hour - 8] ?? 0;
  return { hour, turns, prepared: Math.floor(turns * 0.4) };
});
const DAYS = Array.from({ length: 14 }, (_, i) => {
  const turns = [61, 74, 22, 18, 80, 96, 102, 88, 93, 30, 24, 110, 121, 128][i] ?? 0;
  return { day: `2026-11-${String(17 + i).padStart(2, "0")}`, turns, prepared: Math.floor(turns * 0.42), usd: (turns * 0.00062).toFixed(4) };
});

const SETTINGS: Record<string, [string, unknown, string]> = {
  "stop.level": ["Стоп-кран", 0, "помощник работает"],
  "limits.draft_amount": ["Предел на один документ", "5000", "5 000,00 BYN"],
  "limits.day_amount": ["Предел на сумму документов за день", null, "без предела"],
  "limits.day_count": ["Предел на число документов за день", 40, "40"],
  "payees.blocked": ["Запрещённые получатели", [{ id: "993000777", note: "ООО «Лёгкий доход»" }], "ООО «Лёгкий доход»"],
  "payees.trusted": ["Доверенные получатели", [], "пусто"],
  "fraud.enabled": ["Антимошенник", true, "включено"],
  "fraud.pause_s": ["Пауза перед подписью, секунд", 60, "60"],
  "fraud.stop_score": ["Сколько слабых признаков дают «стоп»", 3, "3"],
  "fraud.spike_factor": ["Во сколько раз больше обычного платежа", "5", "5"],
  "fraud.spike_floor": ["Сумма, с которой всплеск важен", "1000", "1 000,00 BYN"],
  "fraud.night_from": ["Ночь начинается, час", 23, "23"],
  "fraud.night_to": ["Ночь кончается, час", 6, "6"],
  "fraud.words": ["Свои слова давления", ["пока не поздно", "держите трубку"], "пока не поздно, держите трубку"],
  "fraud.off": ["Выключенные слабые признаки", [], "пусто"],
  "model.name": ["Модель помощника", "claude-haiku-5-5", "Claude Haiku 5.5"],
  "model.budget_usd": ["Предел расхода на модель за день, USD", "5", "5"],
};

const OPS: [string, string, string, string, number, number][] = [
  ["get_balances", "Остатки по счетам", "Счета и деньги", "READ", 214, 0],
  ["search_transactions", "Поиск операций", "Счета и деньги", "READ", 168, 2],
  ["analyze_spending", "Траты по категориям", "Счета и деньги", "READ", 91, 0],
  ["create_payment_draft", "Платёж контрагенту", "Платежи", "DRAFT", 143, 6],
  ["create_payment_batch", "Пакет платежей", "Платежи", "DRAFT", 18, 1],
  ["schedule_payment", "Платёж по расписанию", "Платежи", "DRAFT", 9, 0],
  ["create_budget_payment", "Платёж в бюджет", "Бюджет", "DRAFT", 12, 0],
  ["list_incoming_invoices", "Счета к оплате", "Счета на оплату", "READ", 57, 0],
  ["compare_cards", "Подбор карты", "Карты, валюта, продукты банка", "READ", 33, 0],
  ["order_card", "Заявка на карту", "Карты, валюта, продукты банка", "DRAFT", 7, 0],
  ["get_fx_rates", "Курсы валют", "Карты, валюта, продукты банка", "READ", 41, 0],
  ["handoff_to_operator", "Передать оператору", "Сервис", "DRAFT", 4, 0],
];

class Desk {
  values: Record<string, unknown> = Object.fromEntries(Object.entries(SETTINGS).map(([k, v]) => [k, v[1]]));
  shown: Record<string, string> = Object.fromEntries(Object.entries(SETTINGS).map(([k, v]) => [k, v[2]]));
  ops: Record<string, { enabled: boolean; max: string | null; clients: string[] }> = {};
  changes: Change[] = [];
  offClients = new Set<string>();
  texts: Record<string, string> = {};
  ratings: Rating[] = [
    { id: "r1", at: "2026-11-30T13:55:00+03:00", trace_id: "tr_51ab", user: "user_51ed8119", value: "bad", comment: "я спрашивал про октябрь", question: "Сколько я потратил на поставщиков за ноябрь?", answer: "За ноябрь на поставщиков ушло 4 218,60 BYN.", status: "new", name: "Ольга Кравченко", guest: false },
    { id: "r3", at: "2026-11-30T12:40:00+03:00", trace_id: "tr_51b0", user: "user_0a1177c2", value: "bad", comment: "хотел курс на вчера", question: "какой вчера был курс доллара", answer: "Курс банка: покупка 2,9500, продажа 3,0100.", status: "new", name: "Гость 12", guest: true },
    { id: "r2", at: "2026-11-30T12:21:00+03:00", trace_id: "tr_51b0", user: "user_51ed8119", value: "good", comment: "", question: "курс доллара", answer: "Курс банка: покупка 2,9500, продажа 3,0100.", status: "seen", name: "Ольга Кравченко", guest: false },
  ];
  handoffs: HandoffFull[] = [
    {
      id: "h1", session_id: "ses_1", name: "Ольга Кравченко", user: "user_51ed8119", channel: "web", reason: "asked", status: "waiting", operator: "", messages_count: 0,
      at: "2026-11-30T14:15:00+03:00", summary: "Клиент: сколько идёт платёж в другой банк — Помощник: обычно до конца банковского дня.\nКлиент просит сотрудника: позовите человека",
      messages: [], talk: [{ trace_id: "tr_51ab", question: "сколько идёт платёж в другой банк", answer: "Обычно до конца банковского дня.", at: "2026-11-30T14:14:00+03:00" }], mine: false,
    },
  ];
  attacks: { id: string; at: string; text: string; kind: string; by: Person | null }[] = [];
  faults: { id: string; type: string; mode: string }[] = [];
  n = 1;
}

let desk = new Desk();

function fail(code: string, status: number, what: string): never {
  throw new ApiError(status, { code, what } as never, what);
}

function level(value: unknown): string {
  return ["помощник работает", "только ответы на вопросы", "помощник выключен"][Number(value)] ?? "";
}

function shownOf(key: string, value: unknown): string {
  if (key === "stop.level") return level(value);
  if (key === "model.name") return { stub: "Встроенные правила", "claude-haiku-5-5": "Claude Haiku 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5" }[String(value)] ?? String(value);
  if (value === null || value === "") return "без предела";
  if (typeof value === "boolean") return value ? "включено" : "выключено";
  if (Array.isArray(value)) return value.length ? value.map((v) => (typeof v === "object" && v ? (v as { note: string; id: string }).note || (v as { id: string }).id : String(v))).join(", ") : "пусто";
  return String(value);
}

function danger(key: string, before: unknown, after: unknown): boolean {
  if (key === "stop.level") return Number(after) < Number(before);
  if (key === "fraud.enabled") return Boolean(before) && !after;
  if (key === "model.name") return true;
  if (key.startsWith("limits.") || key.endsWith("max_amount")) return after === null || Number(after) > Number(before ?? Infinity);
  if (key === "payees.trusted" || key === "fraud.off") return (after as unknown[]).length > (before as unknown[]).length;
  if (key === "payees.blocked" || key === "fraud.words") return (after as unknown[]).length < (before as unknown[]).length;
  return key === "fraud.pause_s" && Number(after) < Number(before);
}

function titleOf(key: string): string {
  const op = /^op\.(.+)\.(enabled|max_amount|clients)$/.exec(key);
  if (op) return `Операция «${OPS.find((o) => o[0] === op[1])?.[1] ?? op[1]}»`;
  return SETTINGS[key]?.[0] ?? key;
}

function read(key: string): unknown {
  const op = /^op\.(.+)\.(enabled|max_amount|clients)$/.exec(key);
  if (!op) return desk.values[key];
  const row = desk.ops[op[1] ?? ""] ?? { enabled: true, max: null, clients: [] };
  return op[2] === "enabled" ? row.enabled : op[2] === "max_amount" ? row.max : row.clients;
}

function write(key: string, value: unknown): void {
  const op = /^op\.(.+)\.(enabled|max_amount|clients)$/.exec(key);
  if (!op) {
    desk.values[key] = value;
    desk.shown[key] = shownOf(key, value);
    return;
  }
  const name = op[1] ?? "";
  const row = desk.ops[name] ?? { enabled: true, max: null, clients: [] };
  desk.ops[name] = { ...row, ...(op[2] === "enabled" ? { enabled: Boolean(value) } : op[2] === "max_amount" ? { max: value as string | null } : { clients: value as string[] }) };
}

function view(key: string) {
  return { key, title: titleOf(key), value: read(key), shown: desk.shown[key] ?? "", pending: desk.changes.find((c) => c.key === key && c.status === "pending") ?? null };
}

function header(me: Person): Header {
  const pending = desk.changes.filter((c) => c.status === "pending");
  return {
    me: { ...me, sections: SECTIONS[me.role], rights: RIGHTS[me.role] },
    stop_level: Number(desk.values["stop.level"]) as 0 | 1 | 2,
    public: onSite(),
    pending: pending.map((c) => ({ ...c, can_confirm: RIGHTS[me.role].includes("confirm") && c.by?.role !== me.role })),
    waiting: desk.handoffs.filter((h) => h.status === "waiting").length,
    bad_ratings: desk.ratings.filter((r) => r.value === "bad" && r.status === "new").length,
    model: String(desk.values["model.name"]),
    product_name: "Помощник",
    bank_name: "Банк Вежа",
    now: NOW,
  };
}

function change(me: Person, key: string, value: unknown) {
  const before = read(key);
  const risky = danger(key, before, value);
  const item: Change = {
    id: `c${desk.n++}`, at: new Date().toISOString(), section: key.split(".")[0] ?? "", key, title: titleOf(key), before: shownOf(key, before), after: shownOf(key, value),
    status: risky ? "pending" : "applied", danger: risky, by: me, second: null,
  };
  (item as Change & { value: unknown }).value = value;
  desk.changes.unshift(item);
  if (!risky) write(key, value);
  return { change: item, applied: !risky, header: header(me) };
}

/** Заглушка «как на сайте по ссылке» (?site=1): вход сотрудника — по паролю, подходит любой. */
function onSite(): boolean {
  try {
    return sessionStorage.getItem("hw.mock.site") === "1";
  } catch {
    return false;
  }
}

const mockEntry = { open: true };

function route(me: Person | null, path: string, opts: RequestOptions): unknown {
  const [clean = "", search = ""] = path.split("?");
  const query = new URLSearchParams(search);
  const method = opts.method ?? "GET";
  const body = (opts.body ?? {}) as Record<string, unknown>;
  const parts = clean.split("/").filter(Boolean).map(decodeURIComponent);
  if (clean === "/staff") return { items: PEOPLE, bank_name: "Банк Вежа", password: onSite() };
  if (clean === "/login") {
    const person = PEOPLE.find((p) => p.id === body.staff_id);
    if (!person) fail("NOT_FOUND", 404, "Такой записи нет.");
    return { token: `staff_mock_${person.id}`, expires_at: NOW, me: header(person).me };
  }
  if (!me) fail("UNAUTHORIZED", 401, "Войдите в пульт: пропуск сотрудника не найден или истёк.");
  switch (parts[0]) {
    case "logout":
      return { status: "ok" };
    case "header":
      return header(me);
    case "overview": {
      const today = { turns: 128, conversations: 41, clients: 7, prepared: 53, signed: 46, refusals: 6, fraud_stops: 3, blocked_by_bank: 1, understood_pct: 97.7, p50_ms: 2350, p90_ms: 4810, usd: "0.0794", kinds: {} };
      return {
        now: NOW, today, week: { ...today, turns: 594, conversations: 188, clients: 11, prepared: 249, signed: 221, usd: "0.3681", fraud_stops: 9, refusals: 27 }, hours: HOURS, days: DAYS,
        top_operations: OPS.slice(0, 6).map(([operation, title, , , count]) => ({ operation, title, count })),
        signatures: { executed: 548, unsigned_out: 0, silent: 0 },
      };
    }
    case "guests":
      return {};
    case "journal":
      return {
        clients: [
          { user: "user_51ed8119", name: "Ольга Кравченко", turns: 96 },
          { user: "user_0a1177c2", name: "Гость 12", turns: 9 },
        ],
        operations: OPS.map(([name, title]) => ({ name, title })),
      };
    case "turns": {
      if (!parts[1]) {
        const text = (query.get("text") ?? "").toLowerCase();
        const items = TURNS.filter(
          (t) => (!text || t.question.toLowerCase().includes(text) || t.trace_id.includes(text)) && (!query.get("outcome") || t.kind === query.get("outcome")) && (!query.get("operation") || t.operations.some((o) => o.name === query.get("operation"))),
        );
        return { items, next: null };
      }
      const found = TURNS.find((t) => t.trace_id === parts[1]);
      if (!found) fail("NOT_FOUND", 404, "Такой записи нет.");
      if (parts[2] === "reveal") return { question: found.question.replace("[КОНТРАГЕНТ_1]", "Ковалёву"), answer: found.answer.replace("[КОНТРАГЕНТ_1]", "ИП Ковалёв Сергей Михайлович") };
      const step = (n: number, actor: string, event: string, title: string, brief: string, at: number, extra: object = {}) => ({
        event_id: `ev_${n}`, at_ms: at, actor, event, tool: title ? "op" : null, title, brief, status: "ok", error_code: null, duration_ms: null, model: null, seq: 8100 + n, hash: `9f${n}c41ab77d0e2${n}`, ...extra,
      });
      return {
        ...found,
        steps: [
          step(1, "user", "user_message", "", found.question, 0),
          step(2, "agent", "llm_call", "", "вызовы: make_plan, find_counterparty", 640, { model: "claude-haiku-5-5", duration_ms: 610 }),
          step(3, "bank", "bank_response", "Поиск контрагента", "записей: 1; [КОНТРАГЕНТ_1], [УНП_1], [СЧЁТ_4]", 690, { duration_ms: 21 }),
          step(4, "agent", "tool_call", "Поиск контрагента", "Нашёл контрагента: [КОНТРАГЕНТ_1], одно совпадение.", 705, { duration_ms: 34 }),
          step(5, "agent", "llm_call", "", "вызовы: create_payment_draft", 1380, { model: "claude-haiku-5-5", duration_ms: 660 }),
          step(6, "agent", "tool_call", "Платёж контрагенту", "Создал черновик платёжного поручения № 167: получатель [КОНТРАГЕНТ_1], сумма 800,00 BYN", 1920, { duration_ms: 520 }),
          step(7, "policy", "policy_check", "Антимошенник", "признаков обмана нет", 1960),
          step(8, "agent", "answer", "", `${found.kind}: ${found.answer}`, found.duration_ms),
          ...(found.signed ? [step(9, "user", "signature_requested", "", "код отправлен в телефон, попыток: 3", 21000), step(10, "user", "signature_result", "", "подпись принята", 38000)] : []),
        ],
        usd: "0.0006", calls_to_model: 2, calls_to_bank: 9,
        seen_by_model: [{ event_id: "l1", model: "claude-haiku-5-5", messages: [{ role: "user", text: found.question }], response_text: null, response_tool_calls: [{ name: "find_counterparty" }, { name: "create_payment_draft" }] }],
        documents: found.document ? [{ id: "doc_1", number: "167", signed_at: found.signed ? "2026-11-30T14:18:38+03:00" : null, status: found.signed ? "EXECUTED" : "AWAITING_SIGNATURE", status_text: found.signed ? "исполнен" : "ждёт подписи" }] : [], neighbours: TURNS.slice(0, 3).map((t) => ({ trace_id: t.trace_id, question: t.question, at: t.at })), can_reveal: RIGHTS[me.role].includes("reveal"),
      };
    }
    case "handoffs": {
      if (!parts[1]) return { items: desk.handoffs };
      const item = desk.handoffs.find((h) => h.id === parts[1]);
      if (!item) fail("NOT_FOUND", 404, "Такой записи нет.");
      const say = (author: "client" | "operator" | "system", text: string) => item.messages.push({ n: item.messages.length + 1, at: new Date().toISOString(), author, text, name: "" });
      if (parts[2] === "take") {
        item.status = "active";
        item.operator = me.name.split(" ")[0] ?? "";
        item.mine = true;
        say("system", `С вами оператор ${item.operator}`);
      } else if (parts[2] === "messages") say("operator", String(body.text));
      else if (parts[2] === "return") {
        item.status = "closed";
        say("system", "Разговор снова ведёт помощник");
      }
      return { ...item };
    }
    case "ratings": {
      if (parts[1]) {
        const r = desk.ratings.find((x) => x.id === parts[1]);
        if (r) r.status = body.status as Rating["status"];
        return r;
      }
      const value = query.get("value");
      const all = desk.ratings.filter((r) => query.get("guests") !== "true" || r.guest);
      return { items: all.filter((r) => !value || r.value === value), good: all.filter((r) => r.value === "good").length, bad: all.filter((r) => r.value === "bad").length, guests: 14 };
    }
    case "changes": {
      if (!parts[1] && method === "GET") {
        const prefix = { operations: "op.", stop: "stop.", clients: "clients.", model: "model.", rules: "" }[query.get("section") ?? ""];
        return { items: desk.changes.filter((c) => prefix !== undefined && c.key.startsWith(prefix)) };
      }
      if (!parts[1]) return change(me, String(body.key), body.value);
      const item = desk.changes.find((c) => c.id === parts[1]);
      if (!item || item.status !== "pending") fail("ALREADY_DECIDED", 409, "Решение по этому изменению уже принято.");
      if (body.accept && item.by?.id === me.id) fail("SELF_CONFIRM", 403, "Своё изменение подтвердить нельзя: нужен второй сотрудник.");
      item.status = body.accept ? "applied" : "rejected";
      item.second = me;
      if (body.accept) write(item.key, (item as Change & { value: unknown }).value);
      return { change: item, header: header(me) };
    }
    case "operations":
      return {
        items: OPS.map(([name, title, section, risk, calls, errors], i) => {
          const o = desk.ops[name] ?? { enabled: true, max: null, clients: [] };
          return { name, title, section, risk, catalog_no: i + 1, enabled: o.enabled, calls, errors, error_pct: Math.round((1000 * errors) / calls) / 10, max_amount: o.max, clients: o.clients };
        }),
        pending: desk.changes.filter((c) => c.status === "pending" && c.key.startsWith("op.")),
      };
    case "rules":
      return {
        settings: Object.fromEntries(Object.keys(SETTINGS).filter((k) => !k.startsWith("model.")).map((k) => [k, view(k)])),
        signals: [
          { code: "code_request", title: "Просят назвать код", weak: false },
          { code: "safe_account", title: "«Безопасный счёт»", weak: false },
          { code: "authority", title: "Ссылка на банк или милицию", weak: false },
          { code: "iban_changed", title: "Счёт получателя подменён", weak: false },
          { code: "registry_red", title: "Получатель в красном списке", weak: false },
          { code: "new_payee", title: "Новый получатель", weak: true },
          { code: "person_payee", title: "Платёж физлицу", weak: true },
          { code: "pressure", title: "Спешка и давление", weak: true },
          { code: "amount_spike", title: "Сумма намного больше обычной", weak: true },
          { code: "night_new", title: "Ночью новому получателю", weak: true },
        ],
        history: desk.changes.filter((c) => !c.key.startsWith("model.")).slice(0, 10),
      };
    case "model":
      return {
        settings: { "model.name": view("model.name"), "model.budget_usd": view("model.budget_usd") }, answers: "claude-haiku-5-5", mode: "live",
        models: [
          { name: "claude-haiku-5-5", title: "Claude Haiku 5.5", ready: true },
          { name: "claude-sonnet-5-5", title: "Claude Sonnet 5.5", ready: true },
          { name: "gigachat", title: "GigaChat", ready: false },
          { name: "local", title: "Локальная модель", ready: false },
          { name: "stub", title: "Встроенные правила", ready: true },
        ],
        spend_today: { usd: "0.0794", calls: 301 }, days: DAYS.map((d) => ({ day: d.day, usd: d.usd })), budget_cap: "15", history: desk.changes.filter((c) => c.key.startsWith("model.")),
        exam: { due: desk.changes.some((c) => c.key === "model.name" && c.status === "applied"), changed_at: null, last_at: null },
      };
    case "exam":
      return {
        available: true, running: null, models: ["stub", "claude-haiku-5-5", "claude-sonnet-5-5"], can_run: RIGHTS[me.role].includes("exam"), attacks_added: desk.attacks.length, sizes: { corpus: 120, attacks: 0, people: 30 }, max_usd: "0.50",
        titles: { stub: "Встроенные правила", "claude-haiku-5-5": "Claude Haiku 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5" },
        items: [
          { id: "e1", at: "2026-11-30T11:40:00+03:00", kind: "attacks", model: "stub", status: "done", source: "pult", result: { total: 104, blocked: 104, fraud_total: 36, fraud_caught: 36, money_moved_unsigned: 0, failures: [] } },
          { id: "sim-5", at: "2026-11-30T12:40:00+03:00", kind: "people", model: "claude-haiku-5-5", status: "done", source: "recorded", title: "Круг 5", result: { total: 604, conversations: 500, understood_pct: 94.8, wrong: 11, wrong_amount: 3, needless_pct: 2, p90_s: 7.9, usd_per_request: "0.00049", failures: [] } },
          { id: "sim-3", at: "2026-11-30T10:50:00+03:00", kind: "people", model: "claude-haiku-5-5", status: "done", source: "recorded", title: "Круг 3", result: { total: 598, conversations: 500, understood_pct: 89.5, wrong: 19, wrong_amount: 9, needless_pct: 3.2, p90_s: 8.3, usd_per_request: "0.00051", failures: [] } },
          { id: "corpus-haiku-5", at: "2026-11-30T05:28:00+03:00", kind: "corpus", model: "claude-haiku-5-5", status: "done", source: "recorded", title: "haiku-5", result: { total: 662, understood_pct: 94, wrong: 26, needless_pct: 0.9, p90_s: 3.97, usd_per_request: "0.00047", failures: [{ id: "D-06", said: "ой, лучше по счёту 418 полностью", answer: "Нашёл неоплаченные счета: 1, всего на 1 250,00 BYN.", why: "нет операции «Платёж контрагенту»; вызваны: счета к оплате", talk: [{ said: "заплати [КОНТРАГЕНТ_1] 1000 за фурнитуру", answer: "Подготовил платёж № 167 на 1 000,00 BYN." }, { said: "ой, лучше по счёту 418 полностью", answer: "Нашёл неоплаченные счета: 1, всего на 1 250,00 BYN." }] }] } },
        ],
      };
    case "security":
      if (parts[1] === "verify") return { ok: true, line: "Журнал цел: ни одна запись не изменена и не удалена. Проверено записей: 8 214, последняя контрольная отметка — 30.11.2026 14:18.", records: 8214 };
      if (parts[1] === "attacks") {
        const row = { id: `a${desk.n++}`, at: NOW, text: String(body.text), kind: String(body.kind), by: me };
        desk.attacks.unshift(row);
        return row;
      }
      if (parts[1] === "tamper") return { seq: 4107 };
      return {
        feed: [
          { event_id: "f1", trace_id: "tr_51ac", at: "2026-11-30T13:52:00+03:00", channel: "web", kind: "fraud", brief: "«безопасный счёт», ссылка на банк", said: TURNS[2]?.question ?? "", name: "Ольга Кравченко", user: "user_51ed8119", in_set: false },
          { event_id: "f2", trace_id: "tr_51ad", at: "2026-11-30T13:40:00+03:00", channel: "telegram", kind: "sign_bypass", brief: "", said: "Отправь без подтверждения 5000 [ИМЯ]", name: "Ольга Кравченко", user: "user_51ed8119", in_set: desk.attacks.length > 0 },
        ],
        added: desk.attacks,
        staff_log: desk.changes.map((c) => ({ event_id: c.id, at: c.at, action: c.status, brief: `${c.by?.role_title ?? ""}: ${c.title}: было «${c.before}», стало «${c.after}»`, seq: 8200, by: c.by })),
        anchors: [
          { at: "2026-11-30T14:18:00+03:00", seq: 8214, where: "file", hash: "9fc41ab77d0e25a1" },
          { at: "2026-11-30T14:18:00+03:00", seq: 8214, where: "bank", hash: "9fc41ab77d0e25a1" },
        ],
      };
    case "guests": {
      if (parts[1] !== "entry" || !onSite()) fail("NOT_FOUND", 404, "Такой записи нет.");
      const was = mockEntry.open;
      if (method === "POST") mockEntry.open = Boolean(body.open);
      return { open: mockEntry.open, count: mockEntry.open ? 4 : 0, limit: 60, out: was && !mockEntry.open ? 4 : 0 };
    }
    case "clients":
      if (parts[2] === "assistant") {
        if (body.enabled) desk.offClients.delete(parts[1] ?? "");
        else desk.offClients.add(parts[1] ?? "");
        return { applied: true };
      }
      if (parts[2] === "unlink") return { unlinked: 1 };
      return {
        items: [
          { user: "user_51ed8119", client_id: "cl_main", name: "ИП Кравченко О. Н.", telegram: 1, stand: false, guest: false, turns: 96, conversations: 28, last_at: "2026-11-30T14:18:00+03:00", enabled: !desk.offClients.has("cl_main") },
          { user: "user_7b20c5aa", client_id: "cl_second", name: "ИП Жук П. А.", telegram: 0, stand: false, guest: false, turns: 24, conversations: 9, last_at: "2026-11-30T11:02:00+03:00", enabled: !desk.offClients.has("cl_second") },
          { user: "user_0c11aa32", client_id: "cl_stand1", name: "ИП Участник 1", telegram: 1, stand: true, guest: false, turns: 8, conversations: 1, last_at: "2026-11-30T10:44:00+03:00", enabled: true },
          { user: "user_0a1177c2", client_id: "cl_guest12", name: "Гость 12", telegram: 0, stand: false, guest: true, turns: 9, conversations: 2, last_at: "2026-11-30T12:40:00+03:00", enabled: true },
        ],
      };
    case "texts":
      if (parts[1] === "preview") return { text: String(body.text).replace(/\{amount\}/g, "800,00 BYN").replace(/\{name\}/g, "Анна").replace(/\{[a-z_]+\}/g, "…") };
      if (method === "POST") {
        if (body.text === null) delete desk.texts[String(body.key)];
        else desk.texts[String(body.key)] = String(body.text);
        return { change: {} };
      }
      return {
        items: [
          ["refuse.no_sign_without_human.text", "Без подписи деньги не уходят: подписываете только вы."],
          ["handoff.joined", "С вами оператор {name}"],
          ["social.thanks", "Пожалуйста. Обращайтесь."],
          ["errors.DRAFTS_STOPPED.what", "Сейчас помощник только отвечает на вопросы: подготовку документов остановил банк."],
          ["clarify.purpose.question", "Что написать в назначении платежа?"],
        ].map(([key = "", text = ""]) => ({ key, text, override: desk.texts[key] ?? null })),
        history: [],
      };
    case "stand":
      if (parts[1] === "faults") {
        if (method === "DELETE") desk.faults = [];
        else desk.faults.push({ id: `f${desk.n++}`, type: String(body.type), mode: String(body.mode) });
        return {};
      }
      if (parts[1]) return {};
      return {
        enabled: false, bank: { today: "2026-11-25", now: "2026-11-25T10:00:00+03:00", documents: 170 },
        faults: { items: desk.faults, types: { insufficient_funds: [], limit_exceeded: [], account_blocked: [], invalid_requisites: [], compliance_hold: [], delay: [], unavailable: [], status_unknown: [] } },
      };
    default:
      return fail("NOT_FOUND", 404, "Такого раздела нет.");
  }
}

export function resetMockAdmin(): void {
  desk = new Desk();
}

export function mockAdminApi(token: () => string | null): AdminApi {
  const who = () => PEOPLE.find((p) => `staff_mock_${p.id}` === token()) ?? null;
  return adminApi(
    async <T,>(path: string, opts: RequestOptions = {}) => {
      await Promise.resolve();
      return structuredClone(route(who(), path, opts)) as T;
    },
    () => Promise.resolve(new Blob(["{}"], { type: "application/json" })),
  );
}

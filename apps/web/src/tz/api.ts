// Запросы оболочки банка из ТЗ. Данные — только из имитации API организаторов (apps/mockbank_tz):
//   /bank-tz/api/api/v1/…       — их семь запросов (клиент, остаток, контрагенты, документы, создать, заполнить, подписать);
//   /bank-tz/api/internal/v1/…  — чего в их описании нет: вход выбором клиента, код подписи, «телефон», журнал действий.
// Общую сессию интернет-банка (банки «Вежа» и «Брама») этот раздел не трогает: у него свой пропуск и своё хранилище.

const BASE = "/bank-tz/api";
const API = `${BASE}/api/v1`;
const INTERNAL = `${BASE}/internal/v1`;
const STORE = "tz.session.v1";

export type Session = {
  accessToken: string;
  signToken: string;
  phoneToken: string;
  clientId: number;
  userId: number;
  name: string;
};

export type ClientRow = { id: number; name: string; type: string | null; accounts: number; documents: number };

export type Client = {
  id: number;
  name: string;
  unp: string;
  branch?: { id?: number | null; bic?: string | null; nameBic?: string | null } | null;
  type?: { id?: number | null; nameShort?: string | null; description?: string | null } | null;
  lawAddress?: { address?: string | null; country?: string | null; region?: string | null; zip?: string | null } | null;
  contacts?: { chiefName?: string | null; chiefPhone?: string | null } | null;
  accounts: string[];
};

export type Counterparty = { counterparty_id: string; name: string; unp: string; account: string; bank: string; bic: string };

export type Doc = {
  id: number;
  docType: string;
  attributes: { enumName: string; value: string | null }[];
  status: { id: number; name: string; businessDescription?: string | null; iconName?: string; statusColor?: string };
  customerCreatorId: number;
  serviceType: string;
  isFavorite: boolean;
};

/** Запись журнала действий. actor: запрос сделал помощник или сам человек в приложении. */
export type Action = {
  at: string;
  method: string;
  path: string;
  requestId: string;
  status: number;
  ms: number;
  actor?: "assistant" | "client" | "system";
  /** событие аудита: показан черновик, человек подтвердил или отказался, нет ответа, подпись принята */
  kind?: "event";
  event?: "CONFIRMATION_REQUESTED" | "CONFIRMED" | "DECLINED" | "NO_RESPONSE" | "SIGNED";
  documentId?: number | null;
  amount?: string | null;
  payee?: string | null;
  hash?: string;
};
export type BankRequest = {
  id: string;
  number: string;
  type: string;
  title: string;
  status: "DRAFT" | "AWAITING_SIGNATURE" | "SIGNED" | "ACCEPTED" | "EXECUTED" | "REJECTED" | "CANCELLED" | "EXPIRED";
  details?: Record<string, unknown>;
  created_at: string;
};
export type CreditOffer = {
  id: string;
  kind: "overdraft" | "credit";
  title: string;
  limit: string;
  min_amount?: string | null;
  currency: string;
  rate_percent: string;
  term_months?: number | null;
  conditions: string;
};
/** Учебный сбой на запросе API: включается на экране «Сбои банка», действует на своего клиента, сам выключается. */
export type FaultMode = "500" | "empty" | "slow";
export type Faults = Record<string, { mode: FaultMode; until: string }>;
export type PhoneMessage = { id: string; receivedAt: string; text: string; code: string; documentId: number };

/** Отказ банка: код ответа и текст, который банк написал сам. */
export class BankError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function loadSession(): Session | null {
  try {
    const raw = sessionStorage.getItem(STORE);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

export function saveSession(session: Session | null): void {
  try {
    if (session) sessionStorage.setItem(STORE, JSON.stringify(session));
    else sessionStorage.removeItem(STORE);
  } catch {
    // хранилище недоступно — пропуск живёт только в памяти вкладки
  }
}

export function uuid(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  // запасной путь для старых браузеров: вид UUID версии 4
  return "xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx".replace(/x/g, () => Math.floor(Math.random() * 16).toString(16));
}

/** Номер посетителя: на сайте у каждого своя копия данных банка, по номеру она находится после перезагрузки. */
function visitor(): string {
  try {
    // номер посетителя — ключ к его копии данных: живёт только во вкладке, как пропуск (запись 02.12 08:15, п. 3)
    localStorage.removeItem("tz.visitor");
    const known = sessionStorage.getItem("tz.visitor");
    if (known) return known;
    const made = uuid();
    sessionStorage.setItem("tz.visitor", made);
    return made;
  } catch {
    return uuid();
  }
}

/** Ответ банка определённый: отказ пришёл от банка. Нет связи или 5xx — неизвестно, дошёл ли запрос: повтор с тем же ключом. */
export function definite(err: unknown): boolean {
  return err instanceof BankError && err.status >= 400 && err.status < 500;
}

type Options = { token?: string; body?: unknown; key?: string; signal?: AbortSignal };

async function call<T>(method: string, url: string, options: Options = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json", "X-Request-ID": uuid() };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.key) headers["X-Idempotency-Key"] = options.key;
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: "same-origin",
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new BankError(0, "Нет связи с банком. Проверьте соединение и попробуйте ещё раз.");
  }
  let payload: unknown = null;
  try {
    payload = await res.json();
  } catch {
    payload = null;
  }
  if (!res.ok) {
    const body = (payload ?? {}) as { message?: string; error?: { message?: string } | string };
    const inner = typeof body.error === "object" && body.error ? body.error.message : undefined;
    const text = inner || body.message || (res.status >= 500 ? "Банк сейчас не отвечает. Попробуйте ещё раз." : "Банк отклонил запрос.");
    throw new BankError(res.status, text);
  }
  return payload as T;
}

export const bank = {
  clients: (signal?: AbortSignal) => call<ClientRow[]>("GET", `${INTERNAL}/clients`, { signal }),
  login: (clientId: number) => call<Session>("POST", `${INTERNAL}/login`, { body: { clientId, visitor: visitor() } }),
  /** Выход: банк отзывает пропуска этого входа, помощник забывает разговоры. Ответ ни на что не влияет. */
  logout: (s: Session) =>
    Promise.allSettled([
      call("POST", `${INTERNAL}/logout`, { token: s.accessToken, body: {} }),
      fetch("/agent/api/v1/logout", { method: "POST", headers: { Authorization: `Bearer ${s.accessToken}`, "X-Bank": "tz" }, credentials: "same-origin" }),
    ]),
  client: (s: Session, signal?: AbortSignal) => call<Client>("GET", `${API}/clients/${s.clientId}`, { token: s.accessToken, signal }),
  /** Категории документов — своё дополнение к API организаторов (apps/mockbank_tz/ext.py), для статистики. */
  categories: (s: Session, signal?: AbortSignal) =>
    call<{ document_id: string; category: string; reason: string }[]>("GET", `${API}/clients/${s.clientId}/ext/categories`, { token: s.accessToken, signal }),
  /** Заявки в банк (кредит, депозит, карта, справка) — своё дополнение к API организаторов: видны в «Документах». */
  requests: (s: Session, signal?: AbortSignal) =>
    call<BankRequest[]>("GET", `${API}/clients/${s.clientId}/ext/documents`, { token: s.accessToken, signal }),
  /** Кредиты банка — своё дополнение к API организаторов (apps/mockbank_tz/ext.py): чем больше сумма, тем ниже ставка. */
  creditOffers: (s: Session, signal?: AbortSignal) =>
    call<CreditOffer[]>("GET", `${API}/clients/${s.clientId}/ext/credit-offers`, { token: s.accessToken, signal }),
  balance: (s: Session, account: string, signal?: AbortSignal) =>
    call<{ accountNumber: string; balance: string; currency: { alphaCode: string } }>("GET", `${API}/accounts/${encodeURIComponent(account)}/balance`, {
      token: s.accessToken,
      signal,
    }),
  counterparties: (s: Session, signal?: AbortSignal) =>
    call<Counterparty[]>("GET", `${API}/clients/${s.clientId}/counterparties`, { token: s.accessToken, signal }),
  /** Все документы клиента: банк отдаёт страницами по сто. */
  async documents(s: Session, signal?: AbortSignal): Promise<Doc[]> {
    const all: Doc[] = [];
    for (let offset = 0; offset < 5000; offset += 100) {
      const part = await call<Doc[]>("GET", `${API}/clients/${s.clientId}/documents?limit=100&offset=${offset}`, { token: s.accessToken, signal });
      all.push(...part);
      if (part.length < 100) break;
    }
    return all;
  },
  create: (s: Session, key: string) =>
    call<{ id: number }>("POST", `${API}/clients/${s.clientId}/documents`, {
      token: s.accessToken,
      key,
      body: { docType: "PAYDOCBY", serviceType: "MOBILE_CLIENT", customerCreatorId: s.userId },
    }),
  fill: (s: Session, id: number, attributes: Record<string, string | null>, isFavorite?: boolean) =>
    call<Doc>("PATCH", `${API}/clients/${s.clientId}/documents/${id}`, {
      token: s.accessToken,
      body: {
        ...(isFavorite === undefined ? {} : { isFavorite }),
        attributes: Object.entries(attributes).map(([enumName, value]) => ({ enumName, value })),
      },
    }),
  /** Одноразовый код уходит на «телефон» клиента; запрашивает его только пропуск подписи. */
  otp: (s: Session, id: number) =>
    call<{ challengeId: string; expiresAt: string; attemptsLeft: number }>("POST", `${INTERNAL}/clients/${s.clientId}/documents/${id}/otp`, {
      token: s.signToken,
      body: {},
    }),
  sign: (s: Session, id: number, code: string, key: string) =>
    call<Doc>("POST", `${API}/clients/${s.clientId}/documents/${id}/sign`, {
      token: s.signToken,
      key,
      body: { signerId: s.userId, signType: "OTP_SMS", signature: code },
    }),
  phone: (s: Session) => call<PhoneMessage[]>("GET", `${INTERNAL}/phone/messages`, { token: s.phoneToken }),
  actions: (s: Session, signal?: AbortSignal) => call<Action[]>("GET", `${INTERNAL}/actions`, { token: s.accessToken, signal }),
  faults: (s: Session) => call<{ faults: Faults }>("GET", `${INTERNAL}/faults`, { token: s.accessToken }),
  setFault: (s: Session, endpoint: string, mode: FaultMode | "off") =>
    call<{ faults: Faults }>("PUT", `${INTERNAL}/faults/${encodeURIComponent(endpoint)}`, { token: s.accessToken, body: { mode } }),
};

// --- реквизиты документа -------------------------------------------------------------------------------------------
export const A = {
  amount: "COMMON_COLUMNS_AMOUNT",
  purpose: "PAYMENT_PURPOSE",
  account: "COMMON_COLUMNS_CUSTOMER_ACCOUNT",
  date: "COMMON_COLUMNS_DOC_DATE",
  number: "COMMON_COLUMNS_DOC_NUMBER",
  payee: "COMMON_COLUMNS_CONTRAGENT",
  payeeUnp: "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER",
  payeeAccount: "COMMON_COLUMNS_CONTRAGENT_ACCOUNT",
  payeeBank: "CONTRAGENT_BANK_NAME",
  payeeBic: "COMMON_COLUMNS_CONTRAGENT_BANK_BIC",
  payeeCountry: "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE",
  urgency: "PAYMENT_URGENCY",
  type: "PAYMENT_TYPE",
  charges: "CHARGES_TYPE",
  currency: "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE",
  received: "COMMON_COLUMNS_DATE_RECEIVED",
  executed: "COMMON_COLUMNS_DATE_EXECUTION",
  reference: "COMMON_COLUMNS_DOC_REFERENCE",
  payerUnp: "COMMON_COLUMNS_CUSTOMER_UNP",
} as const;

export function attr(doc: Doc, name: string): string {
  return doc.attributes.find((a) => a.enumName === name)?.value ?? "";
}

/** Коды статусов: из описания API; «Черновик» и «Отклонен» узнаём и по названию. */
export type StatusKind = "draft" | "ready" | "second" | "accepted" | "executed" | "rejected";

export function statusKind(doc: Doc): StatusKind {
  const name = doc.status.name.toLowerCase().replace("ё", "е");
  if (doc.status.id === 17041 || name === "исполнен") return "executed";
  if (doc.status.id === 17020 || name === "принят банком") return "accepted";
  if (doc.status.id === 17015 || name.includes("вторую подпись")) return "second";
  if (doc.status.id === 17010 || name === "готов к подписанию") return "ready";
  if (name.startsWith("отклон")) return "rejected";
  return "draft";
}

/** Поступление: получатель — счёт самого клиента, плательщик — не он. Документом клиента (подписать, повторить) оно не
 * является; в черновом наборе организаторов поступлений нет, в своём наборе данных — есть. */
export function isIncoming(doc: Doc, own: string[]): boolean {
  return own.includes(attr(doc, A.payeeAccount)) && !own.includes(attr(doc, A.account));
}

/** Черновик, из которого убрали все реквизиты: так в их API выглядит удалённый документ. */
export function isCleared(doc: Doc): boolean {
  return statusKind(doc) === "draft" && ![A.amount, A.purpose, A.account, A.payee, A.payeeAccount].some((n) => attr(doc, n));
}

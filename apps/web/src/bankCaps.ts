// Что умеет банк — со слов самого банка (GET /v1/capabilities, пропуск «чтение»; договор work/helpers/bank-b-contract.md,
// раздел 5). Какие разделы, вкладки и строки показать, экран решает по этому ответу, а не по тому, какой банк открыт.
import type { Balance } from "./contracts/bank";
import { splitAmount } from "./format/money";

export interface BankFeature {
  key: string;
  title: string;
  /** «депозитов» — для фразы «депозитов в этом банке нет». */
  genitive: string;
  available: boolean;
  /** Чем банк предлагает заменить то, чего у него нет: ключи других возможностей. */
  instead: string[];
  /** Готовая просьба помощнику. */
  ask: string;
}

export interface BankFee {
  code: string;
  title: string;
  text: string;
}

export interface BankLimits {
  single: string | null;
  daily: string | null;
  monthly: string | null;
  currency: string;
}

export interface BankField {
  field: string;
  title: string;
  documents: string[];
  choices: { code: string; title: string }[];
}

export interface BankCapabilities {
  bank: { name: string; code: string; bic: string };
  features: BankFeature[];
  fees: BankFee[];
  limits: BankLimits;
  required_fields: BankField[];
  documents: Record<string, string>;
  numbering: { text: string; example: string };
}

/** Овердрафт к счёту (GET /v1/overdraft). Нет такого продукта — банк отвечает 404, и значения нет. */
export interface Overdraft {
  account_id: string;
  limit: string;
  used: string;
  available: string;
  max_limit: string;
  rate_percent: string;
  debt_due: string | null;
  status: "active" | "off";
  currency: string;
}

type Raw = Record<string, unknown>;

const isRaw = (v: unknown): v is Raw => v !== null && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string => (typeof v === "string" ? v : typeof v === "number" ? String(v) : "");
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const strings = (v: unknown): string[] => list(v).map(str).filter(Boolean);

/** Сумма в договоре — десятичная строка. Всё остальное (число, пусто, мусор) — «предела нет». */
function amount(v: unknown): string | null {
  const text = str(v).trim();
  if (!text || typeof v !== "string") return null;
  try {
    splitAmount(text);
    return text;
  } catch {
    return null;
  }
}

/** Ответ банка → возможности. Чужого и лишнего не берём; это вообще не список возможностей — null. */
export function parseCaps(data: unknown): BankCapabilities | null {
  if (!isRaw(data) || !isRaw(data.bank) || !Array.isArray(data.features)) return null;
  const limits = isRaw(data.limits) ? data.limits : {};
  const numbering = isRaw(data.numbering) ? data.numbering : {};
  return {
    bank: { name: str(data.bank.name), code: str(data.bank.code), bic: str(data.bank.bic) },
    features: data.features.filter(isRaw).flatMap((f) =>
      str(f.key)
        ? [{ key: str(f.key), title: str(f.title), genitive: str(f.genitive), available: f.available === true, instead: strings(f.instead), ask: str(f.ask) }]
        : [],
    ),
    fees: list(data.fees).filter(isRaw).flatMap((f) => (str(f.code) && str(f.text) ? [{ code: str(f.code), title: str(f.title), text: str(f.text) }] : [])),
    limits: { single: amount(limits.single), daily: amount(limits.daily), monthly: amount(limits.monthly), currency: str(limits.currency) || "BYN" },
    required_fields: list(data.required_fields)
      .filter(isRaw)
      .flatMap((f) =>
        str(f.field)
          ? [
              {
                field: str(f.field),
                title: str(f.title),
                documents: strings(f.documents),
                choices: list(f.choices).filter(isRaw).map((c) => ({ code: str(c.code), title: str(c.title) })),
              },
            ]
          : [],
      ),
    documents: isRaw(data.documents) ? Object.fromEntries(Object.entries(data.documents).flatMap(([k, v]) => (str(v) ? [[k, str(v)]] : []))) : {},
    numbering: { text: str(numbering.text), example: str(numbering.example) },
  };
}

/** Овердрафт из ответа банка; суммы не по договору — значения нет, а не «0,00». */
export function parseOverdraft(data: unknown): Overdraft | null {
  if (!isRaw(data)) return null;
  const [limit, used, available, max] = [amount(data.limit), amount(data.used), amount(data.available), amount(data.max_limit)];
  if (limit === null || used === null || available === null || max === null) return null;
  return {
    account_id: str(data.account_id),
    limit,
    used,
    available,
    max_limit: max,
    rate_percent: str(data.rate_percent),
    debt_due: str(data.debt_due) || null,
    status: data.status === "off" ? "off" : "active",
    currency: str(data.currency) || "BYN",
  };
}

/** Возможности, без которых банка не бывает: их показываем и тогда, когда список ещё не пришёл. */
const COMMON = new Set(["payments", "budget", "invoices", "counterparties", "statements", "analytics", "cards", "tariff_plans", "deposits", "credits", "fx"]);

/** Есть ли в банке такая возможность. Банк о ней не сказал — общее показываем, редкое (овердрафт) — нет. */
export function hasFeature(caps: BankCapabilities | null, key: string): boolean {
  return caps?.features.find((f) => f.key === key)?.available ?? COMMON.has(key);
}

/** Хоть одна из возможностей; пустой список — раздел есть всегда. */
export function hasAny(caps: BankCapabilities | null, keys: readonly string[] = []): boolean {
  return keys.length === 0 || keys.some((k) => hasFeature(caps, k));
}

export function feature(caps: BankCapabilities | null, key: string): BankFeature | null {
  return caps?.features.find((f) => f.key === key) ?? null;
}

/** Обязательное поле документа этого вида, если банк его требует. */
export function requiredField(caps: BankCapabilities | null, field: string, docType: string): BankField | null {
  return caps?.required_fields.find((f) => f.field === field && (f.documents.length === 0 || f.documents.includes(docType))) ?? null;
}

/** «2305» → «Аренда» по списку банка; кода в списке нет — пусто. */
export function choiceTitle(caps: BankCapabilities | null, field: string, code: string): string {
  const found = caps?.required_fields.find((f) => f.field === field)?.choices.find((c) => c.code === code);
  return found?.title ?? "";
}

/** Лимит овердрафта из остатка счёта (поле `overdraft`); овердрафта нет или лимит нулевой — null. */
export function overdraftLimit(balance: Pick<Balance, "overdraft"> | null | undefined): string | null {
  const limit = amount(balance?.overdraft);
  return limit && !/^0+(\.0+)?$/.test(limit) ? limit : null;
}

import { config } from "./config";

// В какой банк вошёл человек. Интернет-банк в прототипе один, банков два: у банка Б свой формат API для
// помощника (apps/mockbank_b). Выбор делается на экране входа и живёт в этой вкладке вместе с пропуском.
// Выбор только направляет запросы: кто спрашивает, по-прежнему определяет пропуск, который проверяет сам банк.

export type BankId = "a" | "b";

const STORAGE_KEY = "hw.bank.v1";
const BANK_A_PREFIX = "/bank/api";
const BANK_B_PREFIX = "/bank-b/api";
const AGENT_PREFIX = "/agent/api";

export function currentBank(): BankId {
  try {
    return sessionStorage.getItem(STORAGE_KEY) === "b" ? "b" : "a";
  } catch {
    return "a";
  }
}

export function chooseBank(id: BankId): void {
  try {
    if (id === "b") sessionStorage.setItem(STORAGE_KEY, "b");
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // хранилище недоступно — остаёмся в банке по умолчанию
  }
  document.title = bankName();
  document.documentElement.dataset.bank = id; // вид: чернила банка (src/v7/tokens.css)
}

export function bankName(id: BankId = currentBank()): string {
  return id === "b" ? config.bankBName : config.bankName;
}

/** Адрес банка для выбранного банка: «/bank/api/…» → «/bank-b/api/…». Чужие адреса не трогает. */
export function bankUrl(url: string, id: BankId | "tz" = currentBank()): string {
  if (id !== "b") return url;
  if (url === BANK_A_PREFIX || url.startsWith(`${BANK_A_PREFIX}/`)) return BANK_B_PREFIX + url.slice(BANK_A_PREFIX.length);
  return url;
}

/** Заголовок для помощника: к какому банку относится запрос. Банку он не нужен и ему не уходит. */
export function bankHeaders(url: string, id: BankId | "tz" = currentBank()): Record<string, string> {
  return id !== "a" && (url === AGENT_PREFIX || url.startsWith(`${AGENT_PREFIX}/`)) ? { "X-Bank": id } : {};
}

/** Запущен ли второй банк на этом стенде: экран входа показывает выбор, только если он отвечает. */
export async function bankBAvailable(signal?: AbortSignal): Promise<boolean> {
  // на заглушке второй банк открывают нарочно (тесты и снимки): вход первым экраном остаётся как был
  if (config.apiMode !== "http") return currentBank() === "b";
  try {
    const res = await fetch(`${BANK_B_PREFIX}/health`, { signal, credentials: "same-origin" });
    return res.ok;
  } catch {
    return false;
  }
}

/** «Банк Вежа» → «Банку Вежа»: «подключён к Банку Вежа». Название без слова «Банк» в начале — как есть. */
export function bankDative(name: string): string {
  return name.replace(/^Банк /u, "Банку ");
}

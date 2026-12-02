import { bankHeaders, bankUrl, type BankId } from "../bankChoice";
import { ApiError } from "./errors";

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  token?: string | null;
  body?: unknown;
  idempotencyKey?: string;
  signal?: AbortSignal;
  /** В какой банк — явно (экран «Два банка»); обычно — в тот, куда вошёл человек. */
  bank?: BankId | "tz";
}

/** Ключ идемпотентности для изменяющих запросов: повтор того же нажатия не создаёт второе действие. */
export function newIdempotencyKey(prefix = "web"): string {
  return `${prefix}-${crypto.randomUUID()}`;
}

export async function requestJson<T>(base: string, path: string, opts: RequestOptions = {}): Promise<T> {
  const url = bankUrl(`${base}${path}`, opts.bank);
  const headers: Record<string, string> = { Accept: "application/json", "X-Channel": "web", ...bankHeaders(url, opts.bank) };
  if (opts.token) headers.Authorization = `Bearer ${opts.token}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;

  let res: Response;
  try {
    res = await fetch(url, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      signal: opts.signal,
      credentials: "same-origin",
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, null, "network");
  }

  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const body = data && typeof data === "object" && "error" in data ? (data as { error: object }).error : null;
    throw new ApiError(res.status, body as never, res.statusText);
  }
  return data as T;
}

/** Списки банка — страница {items, next_cursor} (CONTRACTS.md, раздел 2); помощник может вернуть массив. */
export type Page<T> = T[] | { items: T[]; next_cursor?: string | null };

export function itemsOf<T>(data: Page<T>): T[] {
  return Array.isArray(data) ? data : data.items;
}

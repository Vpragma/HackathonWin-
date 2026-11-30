// Тексты пульта банка — texts/admin.ru.json. Отдельный файл: в бандл клиента он не попадает.
import admin from "../../../../texts/admin.ru.json";

type Paths<T, P extends string = ""> = {
  [K in keyof T & string]: K extends `_${string}` ? never : T[K] extends string ? `${P}${K}` : T[K] extends object ? Paths<T[K], `${P}${K}.`> : never;
}[keyof T & string];

export type AdminKey = Paths<typeof admin>;

function lookup(key: string): string | null {
  let node: unknown = admin;
  for (const part of key.split(".")) {
    if (node === null || typeof node !== "object") return null;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" ? node : null;
}

/** Текст пульта по ключу с подстановками. */
export function at(key: AdminKey, params: Record<string, string | number> = {}): string {
  const template = lookup(key);
  if (template === null) throw new Error(`Нет текста ${key} в texts/admin.ru.json`);
  return template.replace(/\{([a-z][a-z0-9_]*)\}/g, (_m, name: string) => String(params[name] ?? ""));
}

/** Текст по ключу, собранному из значения сервера: нового значения тексты могут ещё не знать. */
export function atOr(key: string, fallback: string): string {
  return lookup(key) ?? fallback;
}

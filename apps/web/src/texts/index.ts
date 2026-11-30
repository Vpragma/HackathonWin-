// Тексты интерфейса — из texts/ui.ru.json (владелец — editor). Ключ — путь через точку: "login.demo_button".
// Тип ключа выводится из самого файла: ключа нет — сборка не проходит, а не человек видит «login.demo_button».
import { bankName } from "../bankChoice";
import ui from "../../../../texts/ui.ru.json";
import agent from "../../../../texts/agent.ru.json";
import { config } from "../config";

type Ui = typeof ui;
type Agent = typeof agent;

type StringPaths<T, P extends string = ""> = {
  [K in keyof T & string]: K extends `_${string}`
    ? never
    : T[K] extends string
      ? `${P}${K}`
      : T[K] extends readonly unknown[]
        ? never
        : T[K] extends object
          ? StringPaths<T[K], `${P}${K}.`>
          : never;
}[keyof T & string];

type ListPaths<T, P extends string = ""> = {
  [K in keyof T & string]: K extends `_${string}`
    ? never
    : T[K] extends readonly string[]
      ? `${P}${K}`
      : T[K] extends string
        ? never
        : T[K] extends object
          ? ListPaths<T[K], `${P}${K}.`>
          : never;
}[keyof T & string];

export type TextKey = StringPaths<Ui>;
export type TextListKey = ListPaths<Ui>;
export type AgentTextKey = StringPaths<Agent>;
export type TextParams = Record<string, string | number>;

export class MissingTextValue extends Error {
  constructor(key: string, name: string) {
    super(`Для текста ${key} не передана подстановка {${name}}`);
    this.name = "MissingTextValue";
  }
}

function lookup(path: string, root: unknown = ui): unknown {
  let node: unknown = root;
  for (const part of path.split(".")) {
    if (node === null || typeof node !== "object") return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return node;
}

// Имя банка — того, в который вошёл человек (банков на стенде два), поэтому читается при каждой подстановке.
const BUILT_IN: TextParams = {
  product_name: config.productName,
  get bank_name() {
    return bankName();
  },
};

function fill(key: string, template: string, params: TextParams): string {
  return template.replace(/\{([a-z][a-z0-9_]*)\}/g, (_m, name: string) => {
    const value = params[name] ?? BUILT_IN[name];
    if (value === undefined) {
      // В тестах — падаем; человеку не показываем «{amount}».
      if (import.meta.env.MODE === "test") throw new MissingTextValue(key, name);
      console.error(new MissingTextValue(key, name).message);
      return "";
    }
    return String(value);
  });
}

/** Текст по ключу с подстановками. Числа в подстановки приходят уже отформатированными строками. */
export function t(key: TextKey, params: TextParams = {}): string {
  const value = lookup(key);
  if (typeof value !== "string") throw new Error(`Нет текста ${key} в texts/ui.ru.json`);
  return fill(key, value, params);
}

/** Есть ли текст по ключу: для ключей, собранных из значений контракта, которых texts/ может ещё не знать. */
export function hasText(key: string): key is TextKey {
  return typeof lookup(key) === "string";
}

export function hasAgentText(key: string): key is AgentTextKey {
  return typeof lookup(key, agent) === "string";
}

/** Текст из texts/agent.ru.json: статусы документа, разделы ответа, ошибки по кодам. */
export function tAgent(key: AgentTextKey, params: TextParams = {}): string {
  const value = lookup(key, agent);
  if (typeof value !== "string") throw new Error(`Нет текста ${key} в texts/agent.ru.json`);
  return fill(key, value, params);
}

/** Варианты-кнопки из texts/agent.ru.json: массив {id, label} с подстановками в label. */
export function tAgentOptions(key: string, params: TextParams = {}): { id: string; label: string }[] {
  const value = lookup(key, agent);
  if (!Array.isArray(value)) return [];
  return value
    .filter((o): o is { id: string; label: string } => Boolean(o && typeof o === "object" && "id" in o && "label" in o))
    .map((o) => ({ id: o.id, label: fill(`${key}.${o.id}`, o.label, params) }));
}

/** Список строк из texts/agent.ru.json (примеры фраз операции); списка нет — пусто. */
export function tAgentList(key: string): string[] {
  const value = lookup(key, agent);
  return Array.isArray(value) ? value.map(String) : [];
}

/** Ключи раздела texts/agent.ru.json (служебные, с подчёркиванием, не в счёт). */
export function agentKeys(key: string): string[] {
  const value = lookup(key, agent);
  return value !== null && typeof value === "object" ? Object.keys(value).filter((k) => !k.startsWith("_")) : [];
}

/** Список строк по ключу, например примеры фраз для чата. */
export function tList(key: TextListKey): string[] {
  const value = lookup(key);
  if (!Array.isArray(value)) throw new Error(`Нет списка ${key} в texts/ui.ru.json`);
  return value.map((item, i) => fill(`${key}.${i}`, String(item), {}));
}

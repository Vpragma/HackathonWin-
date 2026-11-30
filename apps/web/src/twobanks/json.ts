// Запрос и ответ банка строками: короткое — в одну строку, длинное — лесенкой. Порядок полей — как прислал банк.

const WIDTH = 64;

function short(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(short).join(", ")}]`;
  if (value !== null && typeof value === "object") {
    const pairs = Object.entries(value).map(([k, v]) => `${JSON.stringify(k)}: ${short(v)}`);
    return pairs.length ? `{${pairs.join(", ")}}` : "{}";
  }
  return JSON.stringify(value) ?? "null";
}

const nested = (value: unknown): boolean => value !== null && typeof value === "object" && Object.values(value).some((v) => v !== null && typeof v === "object");

/** Значение → строки текста. В одну строку — только простое и короткое: список из списков разворачивается всегда. */
export function pretty(value: unknown, indent = 0, head = "", width = WIDTH): string[] {
  const pad = "  ".repeat(indent);
  const one = `${pad}${head}${short(value)}`;
  if (value === null || typeof value !== "object" || (!nested(value) && one.length <= width)) return [one];
  const list = Array.isArray(value);
  const items: [string, unknown][] = list ? value.map((v) => ["", v]) : Object.entries(value).map(([k, v]) => [`${JSON.stringify(k)}: `, v]);
  if (items.length === 0) return [one];
  const lines = [`${pad}${head}${list ? "[" : "{"}`];
  items.forEach(([key, v], i) => {
    const inner = pretty(v, indent + 1, key, width);
    if (i < items.length - 1) inner[inner.length - 1] += ",";
    lines.push(...inner);
  });
  lines.push(`${pad}${list ? "]" : "}"}`);
  return lines;
}

export interface Token {
  kind: "key" | "string" | "number" | "word" | "plain";
  text: string;
}

const TOKEN = /("(?:[^"\\]|\\.)*")(\s*:)?|(-?\d+(?:\.\d+)?)|\b(true|false|null)\b/g;

/** Строка → части для раскраски: имя поля, текст, число, слово. */
export function tokens(line: string): Token[] {
  const out: Token[] = [];
  let pos = 0;
  for (const m of line.matchAll(TOKEN)) {
    if (m.index > pos) out.push({ kind: "plain", text: line.slice(pos, m.index) });
    if (m[1]) {
      out.push({ kind: m[2] ? "key" : "string", text: m[1] });
      if (m[2]) out.push({ kind: "plain", text: m[2] });
    } else out.push({ kind: m[3] ? "number" : "word", text: m[0] });
    pos = m.index + m[0].length;
  }
  if (pos < line.length) out.push({ kind: "plain", text: line.slice(pos) });
  return out;
}

/** Адрес запроса целиком: путь и параметры, как ушло в банк. */
export function address(path: string, query: Record<string, unknown> | null | undefined): string {
  const pairs = Object.entries(query ?? {}).flatMap(([k, v]) => (Array.isArray(v) ? v : [v]).map((x) => `${k}=${String(x)}`));
  return pairs.length ? `${path}?${pairs.join("&")}` : path;
}

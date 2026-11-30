/// <reference types="node" />
/**
 * Один вид в двух темах (запись человека 30.11.2026, пункт А: палитры убраны совсем): контраст AA для каждой пары
 * «текст — фон» считается кодом, а не на глаз; палитр и старых готовых значений не осталось нигде.
 */
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
const CSS = readFileSync(join(SRC, "design", "colors.css"), "utf-8");

/** Блоки вида :root[data-theme="dark"] { --имя: #значение; … } */
function blocks(): Map<string, Map<string, string>> {
  const out = new Map<string, Map<string, string>>();
  const re = /:root\[data-theme="(dark|light)"\]\s*\{([^}]*)\}/g;
  for (const m of CSS.matchAll(re)) {
    const tokens = new Map<string, string>();
    for (const t of m[2].matchAll(/--([\w-]+):\s*([^;]+);/g)) tokens.set(t[1], t[2].trim());
    out.set(m[1], tokens);
  }
  return out;
}

function channel(c: number): number {
  const s = c / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  const v = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16));
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// Текст — 4,5 : 1; крупные знаки, рамки и доли графиков — 3 : 1 (WCAG 2.2, 1.4.3 и 1.4.11).
const PAIRS: [fg: string, bg: string, min: number][] = [
  ["color-text", "color-bg", 4.5],
  ["color-text", "color-surface", 4.5],
  ["color-text", "color-surface-raised", 4.5],
  ["color-text-muted", "color-surface", 4.5],
  ["color-text-subtle", "color-surface", 4.5],
  ["color-on-brand", "color-brand", 4.5],
  ["color-on-field", "color-field", 4.5],
  ["color-on-field-muted", "color-field", 4.5],
  ["color-on-attention", "color-attention", 4.5],
  ["color-attention", "color-surface", 3],
  ["color-border-strong", "color-surface", 3],
  ["color-focus", "color-bg", 3],
  ["color-brand", "color-surface", 3],
  ["color-ok", "color-surface", 4.5],
  ["color-warn", "color-surface", 4.5],
  ["color-danger", "color-surface", 4.5],
  ["color-info", "color-surface", 4.5],
  ["cat-rent", "color-surface", 3],
  ["cat-suppliers", "color-surface", 3],
  ["cat-taxes", "color-surface", 3],
  ["cat-salary", "color-surface", 3],
  ["disc-ink", "disc-hi", 3],
  ["disc-ink", "disc-lo", 3],
  ["bubble-ink", "bubble-hi", 4.5],
  ["bubble-ink", "bubble-lo", 4.5],
  ["hero-ink", "hero-hi", 4.5],
  ["hero-ink", "hero-lo", 4.5],
  ["hero-muted", "hero-hi", 4.5],
  ["hero-muted", "hero-lo", 4.5],
  ["voice-ink", "voice-surface", 4.5],
  ["danger-ink", "danger-fill", 4.5],
  ["color-text", "tonal", 4.5],
  ["cat-travel", "color-surface", 3],
  ["cat-fuel", "color-surface", 3],
  ["cat-groceries", "color-surface", 3],
  ["cat-cafe", "color-surface", 3],
  ["cat-rent-ink", "cat-rent-surface", 4.5],
  ["cat-taxes-ink", "cat-taxes-surface", 4.5],
];

function files(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name === "contracts") continue;
      out.push(...files(full));
    } else if (/\.(css|tsx|ts)$/.test(name) && !name.endsWith("colors.test.ts")) {
      out.push(full);
    }
  }
  return out;
}

describe("цвета: один вид, две темы", () => {
  const all = blocks();

  it("есть обе темы, и больше ничего", () => {
    expect([...all.keys()].sort()).toEqual(["dark", "light"]);
  });

  it("палитр нет: ни атрибута, ни переключателя, ни образцов", () => {
    const left: string[] = [];
    for (const path of files(SRC)) {
      const text = readFileSync(path, "utf-8");
      if (/data-palette|setPalette|usePalette|--swatch-|client-menu__palette|data-accent|data-variant|data-font|data-layout|palettes\.css|variant-b/.test(text)) left.push(path);
    }
    expect(left).toEqual([]);
  });

  it("файлов палитр и вариантов нет, в коде стилей — ни одного названия прошлых видов", () => {
    for (const gone of ["design/palettes.css", "styles/variant-b.css"]) expect(existsSync(join(SRC, gone)), gone).toBe(false);
    const texts = readFileSync(join(SRC, "..", "..", "..", "texts", "ui.ru.json"), "utf-8");
    expect(texts).not.toMatch(/палитр|Ультрамарин|«Пуща»|«Вишня»/i);
  });

  it("адрес и память браузера не выбирают вид: только тема и лицо помощника", () => {
    const readers: string[] = [];
    for (const path of files(SRC)) {
      if (/[\/]admin[\/]|\.test\.tsx?$/.test(path)) continue;
      const text = readFileSync(path, "utf-8");
      for (const m of text.matchAll(/searchParams?\)?\.get\("([\w-]+)"\)|URLSearchParams\([^)]*\)\.get\("([\w-]+)"\)/g)) {
        const name = m[1] ?? m[2];
        if (["palette", "variant", "font", "home", "accent", "look", "skin"].includes(name)) readers.push(`${path}: ?${name}`);
      }
    }
    expect(readers).toEqual([]);
  });

  it("у обеих тем — один набор имён", () => {
    const names = [...all.values()].map((t) => [...t.keys()].sort().join(","));
    expect(new Set(names).size).toBe(1);
  });

  for (const [key, tokens] of blocks()) {
    it(`${key}: каждая пара «текст — фон» проходит AA`, () => {
      const failed: string[] = [];
      for (const [fg, bg, min] of PAIRS) {
        const a = tokens.get(fg);
        const b = tokens.get(bg);
        expect(a, `${key}: нет --${fg}`).toMatch(/^#[0-9a-f]{6}$/);
        expect(b, `${key}: нет --${bg}`).toMatch(/^#[0-9a-f]{6}$/);
        const ratio = contrast(a!, b!);
        if (ratio + 1e-9 < min) failed.push(`${fg} на ${bg}: ${ratio.toFixed(2)} < ${min}`);
      }
      expect(failed).toEqual([]);
    });
  }

  it("«нужны вы» — янтарный, не цвет бренда", () => {
    for (const [key, tokens] of all) {
      expect(tokens.get("color-attention"), key).not.toBe(tokens.get("color-field"));
      expect(tokens.get("color-attention"), key).not.toBe(tokens.get("color-brand"));
    }
  });
});

describe("старых готовых значений нет", () => {
  // Цвета второго круга (docs/16, «Что не так сейчас», п. 1): малиновый, зелёный прихода, серый фон и плитка.
  const OLD = ["#d6336c", "#3dd68c", "#ff6f9f", "#c2255c", "#0c0c0c", "#171717", "#24242c"];

  it("ни в одном файле интерфейса", () => {
    const found: string[] = [];
    for (const path of files(SRC)) {
      const text = readFileSync(path, "utf-8").toLowerCase();
      for (const old of OLD) if (text.includes(old)) found.push(`${path}: ${old}`);
    }
    expect(found).toEqual([]);
  });
});

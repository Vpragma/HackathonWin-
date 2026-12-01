/// <reference types="node" />
/** Вид v7: контраст каждой пары «текст — фон» в двух банках и двух темах; ступени кегля суммы по числу цифр. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { amountStep } from "./Paper";

const CSS = readFileSync(join(process.cwd(), "src", "v7", "tokens.css"), "utf-8");

function block(selector: string): Record<string, string> {
  const at = CSS.indexOf(`\n${selector} {`);
  if (at < 0) throw new Error(`нет блока ${selector}`);
  const body = CSS.slice(CSS.indexOf("{", at) + 1, CSS.indexOf("\n}", at));
  return Object.fromEntries([...body.matchAll(/--(p7-[\w-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
}

const lum = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a: string, b: string) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// [текст, фон, не меньше]
const PAIRS: [string, string, number][] = [
  ["p7-text", "p7-paper", 12],
  ["p7-text2", "p7-paper", 6],
  ["p7-text2", "p7-tint", 4.5],
  ["p7-faint", "p7-paper", 4.5],
  ["p7-ink", "p7-paper", 5],
  ["p7-ink", "p7-tint", 4.5],
  ["p7-on-fill", "p7-fill", 5],
  ["p7-on-fill2", "p7-fill", 4.5],
  ["p7-on-fill", "p7-fill-deep", 5],
  ["p7-on", "p7-desk", 12],
  ["p7-on2", "p7-desk", 5.5],
  ["p7-on2", "p7-field", 5],
  ["p7-on", "p7-field", 10],
  ["p7-ink-on-desk", "p7-desk", 3],
  ["p7-field-edge", "p7-desk", 3],
  ["p7-accent-text", "p7-desk", 4.5],
  ["p7-accent-text", "p7-field", 4.5],
  ["p7-on-fill", "p7-red-fill", 5],
  ["p7-pale", "p7-red-fill", 4.5],
  ["p7-red", "p7-red-soft", 4.5],
  ["p7-ok", "p7-ok-soft", 4.5],
  ["p7-text", "p7-red-soft", 7],
  ["p7-red", "p7-paper", 4.5],
  ["p7-ok", "p7-paper", 4.5],
  ["p7-ok-on-desk", "p7-desk", 4.5],
];

const base = block(":root");
const dark = block(':root[data-theme="dark"]');
const b = block(':root[data-bank="b"]');
const LOOKS: Record<string, Record<string, string>> = {
  "Вежа, светлая": base,
  "Вежа, тёмная": { ...base, ...dark },
  "Брама, светлая": { ...base, ...b },
  "Брама, тёмная": { ...base, ...dark, ...b, ...block(':root[data-bank="b"][data-theme="dark"]') },
};

describe("вид v7: краски", () => {
  for (const [name, look] of Object.entries(LOOKS)) {
    it(`${name}: каждая пара читается`, () => {
      const bad = PAIRS.map(([fg, bg, min]) => ({ pair: `${fg} / ${bg}`, value: contrast(look[fg], look[bg]), min })).filter((x) => x.value < x.min);
      expect(bad.map((x) => `${x.pair}: ${x.value.toFixed(2)} < ${x.min}`)).toEqual([]);
    });
  }

  it("ночью бумага не слепит: к столу не больше 12 : 1", () => {
    for (const name of ["Вежа, тёмная", "Брама, тёмная"]) expect(contrast(LOOKS[name]["p7-paper"], LOOKS[name]["p7-desk"]), name).toBeLessThanOrEqual(12);
  });

  it("банк меняет чернила и стол, а не только знак", () => {
    expect(b["p7-ink"]).not.toBe(base["p7-ink"]);
    expect(b["p7-desk"]).not.toBe(base["p7-desk"]);
  });
});

/** Прежние краски на бумаге (--color-*, --cat-*): светлый набор листа и его тёмная замена. */
describe("вид v7: прежние краски на бумаге", () => {
  const scope = (selector: string): Record<string, string> => {
    const at = CSS.indexOf(`\n${selector},`);
    if (at < 0) throw new Error(`нет набора ${selector}`);
    const body = CSS.slice(CSS.indexOf("{", at) + 1, CSS.indexOf("\n}", at));
    return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]]));
  };
  const light = scope(".p7");
  const night = { ...light, ...scope(':root[data-theme="dark"] .p7') };
  for (const [name, set, paper] of [["светлая", light, base["p7-paper"]], ["тёмная", night, dark["p7-paper"]]] as const) {
    it(`${name}: текст категорий и пометок читается на бумаге и на своей подложке, доли графиков видны`, () => {
      const bad: string[] = [];
      const need = (fg: string, bg: string, min: number, what: string) => {
        const value = contrast(fg, bg);
        if (value < min) bad.push(`${what}: ${value.toFixed(2)} < ${min}`);
      };
      for (const [key, value] of Object.entries(set)) {
        if (/^cat-[a-z]+$/.test(key)) need(value, paper, 3, key);
        if (/^cat-[a-z]+-ink$/.test(key)) {
          need(value, paper, 4.5, key);
          const own = set[key.replace("-ink", "-surface")];
          if (own) need(value, own, 4.5, `${key} на своей подложке`);
        }
        if (/^color-(warn|info|signal|neutral|attention)$/.test(key)) {
          need(value, paper, 4.5, key);
          const own = set[`${key}-surface`];
          if (own) need(value, own, 4.5, `${key} на своей подложке`);
        }
      }
      expect(Object.keys(set).filter((k) => k.startsWith("cat-")).length).toBeGreaterThan(30);
      expect(bad).toEqual([]);
    });
  }
});

describe("вид v7: ступени числа", () => {
  it("до 999, до 9 999, до 999 999 и больше", () => {
    expect(["875.00", "1251.20", "12900.00", "999999.99", "12900000.00"].map(amountStep)).toEqual([0, 1, 2, 2, 3]);
    expect(amountStep("-800")).toBe(0);
  });
});

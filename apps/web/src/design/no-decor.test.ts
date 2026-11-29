/// <reference types="node" />
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Строгий вид без украшений (work/HUMAN.md, запись 16:20, раздел Б; work/DESIGN-V2.md, раздел 6). В стилях нет:
 * свечений и теней цвета акцента, градиентов-украшений, пунктирных рамок, цветных полос у плашек, «таблеток»
 * вне быстрых действий. Тест рядом с проверкой «нет цветов в лоб» — чтобы это не вернулось.
 */
const SRC = join(process.cwd(), "src");

function cssFiles(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) out.push(...cssFiles(path));
    else if (name.endsWith(".css")) out.push(path);
  }
  return out;
}

const FILES = cssFiles(SRC).map((path) => ({ path: path.slice(SRC.length + 1).replace(/\\/g, "/"), text: readFileSync(path, "utf-8") }));

function rules(text: string): string[] {
  // декларации без комментариев
  return text
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .split(/[;{}]/)
    .map((d) => d.trim())
    .filter(Boolean);
}

function offenders(test: (decl: string) => boolean): string[] {
  const out: string[] = [];
  for (const f of FILES) for (const d of rules(f.text)) if (test(d)) out.push(`${f.path}: ${d}`);
  return out;
}

describe("строгий вид: без украшений", () => {
  it("стилей достаточно, чтобы проверка что-то значила", () => {
    expect(FILES.length).toBeGreaterThan(8);
  });

  it("нет свечений: тени цвета акцента и слова «glow»", () => {
    const bad = offenders((d) => /glow/i.test(d) || (/box-shadow|filter|text-shadow/.test(d) && /--color-brand/.test(d)));
    expect(bad).toEqual([]);
  });

  it("нет градиентов-украшений: цветных переливов (затухание к фону и бегущая полоса загрузки — не украшение)", () => {
    const colored = /--color-(brand|signal|agent|human|info|ok|warn|danger|cat)/;
    const bad = offenders((d) => /gradient\(/.test(d) && colored.test(d));
    expect(bad).toEqual([]);
  });

  it("нет пунктирных и точечных рамок", () => {
    const bad = offenders((d) => /^(border|outline)[\w-]*\s*:/.test(d) && /\b(dashed|dotted)\b/.test(d));
    expect(bad).toEqual([]);
    const token = offenders((d) => /^--line-prepared\s*:/.test(d) && /dashed|dotted/.test(d));
    expect(token).toEqual([]);
  });

  it("нет цветных полос у плашек: левая рамка или внутренняя тень цветом статуса", () => {
    const tone = /--color-(warn|danger|info|ok|brand|agent|human|signal)|--tone/;
    const bad = offenders(
      (d) => (/^border-left\s*:/.test(d) && tone.test(d)) || (/^box-shadow\s*:/.test(d) && /inset\s+\d+px\s+0\s+0/.test(d) && tone.test(d)),
    );
    expect(bad).toEqual([]);
  });

  it("нет ореолов вокруг элементов: «кольцо» тенью цвета акцента", () => {
    const bad = offenders((d) => /^box-shadow\s*:/.test(d) && /0\s+0\s+0\s+\d+px\s+var\(--color-(brand|signal)/.test(d));
    expect(bad).toEqual([]);
  });
});

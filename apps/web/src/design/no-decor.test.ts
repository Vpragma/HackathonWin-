/// <reference types="node" />
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Украшения — по новым правилам (docs/17-design-v4.md, п. 2): запреты штаба на свечение, градиенты, искру, капсулы
 * и пунктир сняты; мерка — красиво и на уровне образцов по вердикту проверяющего. Что остаётся правилом и что
 * проверяет этот тест: свечение — только у знака помощника и кольца трат (совет проверяющего при выборе акцента,
 * work/design-v4/choice.md: «свечение оставить только у шара и кольца трат, не на тексте и рамках»).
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

/** Правила CSS: селектор и тело, без комментариев. */
function blocks(text: string): { selector: string; body: string }[] {
  const clean = text.replace(/\/\*[\s\S]*?\*\//g, "");
  const out: { selector: string; body: string }[] = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  for (const m of clean.matchAll(re)) out.push({ selector: m[1].trim(), body: m[2] });
  return out;
}

// + тень у нарисованных предметов (docs/17, шаг 4: «SVG, градиенты и тени разрешены»): карта банка
const GLOW_PLACES = [".assistant-mark", ".donut__glow", ".card-art"];

describe("украшения по правилам четвёртого круга", () => {
  it("стилей достаточно, чтобы проверка что-то значила", () => {
    expect(FILES.length).toBeGreaterThan(5);
  });

  it("свечение (drop-shadow) — только у знака помощника, кольца трат и нарисованной карты", () => {
    const found: string[] = [];
    for (const f of FILES) {
      for (const b of blocks(f.text)) {
        if (/drop-shadow\(/.test(b.body) && !GLOW_PLACES.some((p) => b.selector.includes(p))) found.push(`${f.path}: ${b.selector}`);
      }
    }
    expect(found).toEqual([]);
  });
});

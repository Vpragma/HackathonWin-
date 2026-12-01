/// <reference types="node" />
/**
 * Ни одного цвета «в лоб» в компонентах (docs/12-design-v2.md, раздел 2): цвета живут только в
 * design/themes.css и design/tokens.css, остальное берёт их через var(--…). Иначе вторая тема «протечёт»:
 * цвет, вписанный прямо в компонент, не поменяется при смене темы.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { describe, expect, it } from "vitest";

// Тесты запускаются из apps/web (vitest root): исходники — в src/.
const SRC = join(process.cwd(), "src");
const ALLOWED = new Set([join("design", "themes.css"), join("design", "tokens.css"), join("design", "colors.css"), join("v7", "tokens.css"), join("tz", "tokens.css")]);

const HEX = /(?<![\w&])#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3}(?:[0-9a-fA-F]{2})?)?(?![\w-])/g;
const FUNC = /\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(/g;
const NAMED = /(?:^|[\s:,(])(?:white|black|red|blue|green|gray|grey|orange|yellow|purple|pink|navy|silver)(?=[\s;,)!]|$)/g;

function files(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name === "contracts" || name === "e2e" || name === "test") continue;
      out.push(...files(full));
    } else if (/\.(css|tsx|ts)$/.test(name) && !/\.test\.tsx?$/.test(name)) {
      out.push(full);
    }
  }
  return out;
}

/** Комментарии не в счёт: в них пишут, какой цвет и почему. */
function code(text: string, css: boolean): string {
  let out = text.replace(/\/\*[\s\S]*?\*\//g, " ");
  if (!css) out = out.replace(/(^|[^:])\/\/.*$/gm, "$1");
  return out;
}

function violations(path: string): string[] {
  const rel = relative(SRC, path);
  if (ALLOWED.has(rel)) return [];
  const css = path.endsWith(".css");
  const text = code(readFileSync(path, "utf8"), css);
  const found: string[] = [];
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    const hits = [...line.matchAll(HEX), ...line.matchAll(FUNC)].map((m) => m[0]);
    if (css) {
      const decl = line.includes(":") && !line.trim().startsWith("@") ? line.slice(line.indexOf(":") + 1) : "";
      hits.push(...[...decl.matchAll(NAMED)].map((m) => m[0].trim()));
    } else {
      // в .tsx — только значения стилей и атрибутов SVG
      for (const m of line.matchAll(/(?:fill|stroke|color|background|stopColor)\s*[=:]\s*["'{]\s*["']?([a-z]+)["']?/gi)) {
        if (/^(white|black|red|blue|green|gray|grey|orange|yellow|purple|pink)$/i.test(m[1])) hits.push(m[1]);
      }
    }
    for (const hit of hits) found.push(`${rel.split(sep).join("/")}:${i + 1}: ${hit}`);
  });
  return found;
}

describe("цвета только из токенов", () => {
  it("в компонентах и стилях нет цветов «в лоб»", () => {
    const list = files(SRC);
    expect(list.length).toBeGreaterThan(50); // проверка действительно видит исходники
    expect(list.flatMap(violations)).toEqual([]);
  });

  it("проверка ловит цвет «в лоб»: шестнадцатеричный, rgb() и словом", () => {
    const sample = ".x { color: #ff0000; background: rgb(0 0 0 / 0.5); border-color: white; }";
    const hits = [...code(sample, true).matchAll(HEX), ...code(sample, true).matchAll(FUNC)].map((m) => m[0]);
    expect(hits).toEqual(["#ff0000", "rgb("]);
    expect([..." white;".matchAll(NAMED)].length).toBe(1);
  });
});

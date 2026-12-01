/// <reference types="node" />
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { describe, expect, it } from "vitest";

/** Классы главной (home7…) заводит только home.css: чужое правило с тем же именем однажды залило главную чернилами. */
const SRC = join(process.cwd(), "src");
const cssFiles = (dir: string): string[] =>
  readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? cssFiles(path) : name.endsWith(".css") ? [path] : [];
  });

describe("имена классов главной", () => {
  it("правил для home7 нет нигде, кроме home.css", () => {
    const found = cssFiles(SRC).filter((path) => /\.home7\b/.test(readFileSync(path, "utf-8"))).map((path) => relative(SRC, path).split(sep).join("/"));
    expect(found).toEqual(["v7/home.css", "v8/v8.css"]);
  });

  it("обёртка и строки главной носят только свои имена", () => {
    const code = ["v4/AssistantHome.tsx", "v7/HomeSheet.tsx"].map((p) => readFileSync(join(SRC, p), "utf-8")).join("\n");
    expect(code).toContain('className="home7 ph"');
    expect(code).not.toMatch(/["'\s`]h7(-\w+)?["'\s`]/);
  });
});

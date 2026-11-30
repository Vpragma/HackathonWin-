import { describe, expect, it } from "vitest";
import { opening } from "./ReadView";

const line = (text: string) => [{ text }];

describe("начало длинного ответа на телефоне", () => {
  it("заголовок с двоеточием не остаётся без строк под ним", () => {
    const rows = Array.from({ length: 8 }, (_, i) => line(`- ИП Ковалёв С. М., аренда за месяц номер ${i + 1}, 800,00 BYN`));
    const { lines, cut } = opening([line("Самые крупные траты за ноябрь — 10:"), ...rows]);
    expect(lines.length).toBeGreaterThan(1);
    expect(lines.length).toBeLessThanOrEqual(5);
    expect(cut).toBe(true);
  });

  it("даже если первая строка под заголовком длинная", () => {
    const { lines } = opening([line("Нашёл один платёж:"), line("- ".padEnd(260, "а")), line("- второй")]);
    expect(lines).toHaveLength(2);
  });

  it("один длинный абзац режется целыми фразами", () => {
    const text = "Первая фраза про деньги на счёте. ".repeat(12).trim();
    const { lines, cut } = opening([line(text)]);
    expect(cut).toBe(true);
    expect(lines[0][0].text).toMatch(/\.$/);
    expect(lines[0][0].text!.length).toBeLessThanOrEqual(240);
  });

  it("короткий ответ остаётся целиком", () => {
    expect(opening([line("На счёте 3 870,40 BYN.")])).toEqual({ lines: [line("На счёте 3 870,40 BYN.")], cut: false });
  });
});

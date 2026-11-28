import { describe, expect, it } from "vitest";
import { hasServiceTraces, humanFormula } from "./formula";

const facts = [
  { id: "f8", label: "К списанию" },
  { id: "f9", label: "Доступно — Расчётный счёт BYN" },
];

describe("служебные следы в показанном тексте (docs/11, раздел 4, п. 13)", () => {
  it("формула расчёта показывает подписи фактов, а не их служебные имена", () => {
    expect(humanFormula("f9 − f8", facts)).toBe("«Доступно — Расчётный счёт BYN» − «К списанию»");
    expect(hasServiceTraces(humanFormula("f9 − f8", facts))).toBe(false);
  });

  it("имя факта без подписи не показывается вовсе", () => {
    expect(humanFormula("f9 − f77 − сумма платежа", facts)).toBe("«Доступно — Расчётный счёт BYN» − … − сумма платежа");
  });

  it("ловит незаполненную подстановку и имя факта", () => {
    expect(hasServiceTraces("Уточняю период: «{phrase}»")).toBe(true);
    expect(hasServiceTraces("расчёт по данным банка: f9 − f8")).toBe(true);
    expect(hasServiceTraces("Расчёт: «Доступно» − «К списанию»")).toBe(false);
  });

  it("не путает со следами отпечаток, суммы и номера", () => {
    expect(hasServiceTraces("Отпечаток F599-B4A9. Подпись действует только для этих полей.")).toBe(false);
    expect(hasServiceTraces("Платёжное поручение № 139, 800,00 BYN")).toBe(false);
    expect(hasServiceTraces("Счёт № ТИ-0640, форма f-12a")).toBe(false);
  });
});

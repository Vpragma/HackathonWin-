import { describe, expect, it } from "vitest";
import { plainSpaces, startTypography, typo } from "./typo";

const NBSP = " ";

describe("типограф показа", () => {
  it("привязывает короткое слово к следующему", () => {
    expect(typo("Ждёт по реквизитам")).toBe(`Ждёт по${NBSP}реквизитам`);
    expect(plainSpaces(typo("Ждёт по реквизитам"))).toBe("Ждёт по реквизитам");
  });

  it("не трогает узкие подписи с data-typo=off: слово не рвётся посреди", () => {
    const root = document.createElement("div");
    root.innerHTML = '<p>Платёж по реквизитам</p><span data-typo="off">По реквизитам</span>';
    const stop = startTypography(root);
    stop();
    expect(root.querySelector("p")?.textContent).toBe(`Платёж по${NBSP}реквизитам`);
    expect(root.querySelector("span")?.textContent).toBe("По реквизитам");
  });
});

import { describe, expect, it } from "vitest";
import { formatMoney, MoneyFormatError, NBSP, MINUS } from "./money";
import { formatIban, shortIban } from "./iban";
import { formatDate, formatTime } from "./date";
import { HIDDEN_MARK, revealHidden } from "./text";

const s = (text: string) => text.replaceAll(" ", NBSP);

describe("formatMoney", () => {
  it("строка из API «1250.00» → «1 250,00 BYN» с неразрывными пробелами", () => {
    expect(formatMoney("1250.00", "BYN")).toBe(`1${NBSP}250,00${NBSP}BYN`);
  });

  it("раскладывает по разрядам и ставит запятую", () => {
    expect(formatMoney("1250.00", "BYN")).toBe(s("1 250,00 BYN"));
    expect(formatMoney("3870.4", "BYN")).toBe(s("3 870,40 BYN"));
    expect(formatMoney("1234567.89")).toBe(s("1 234 567,89"));
    expect(formatMoney("0.01", "BYN")).toBe(s("0,01 BYN"));
    expect(formatMoney("800", "BYN")).toBe(s("800,00 BYN"));
  });

  it("минус — типографский, ноль без знака", () => {
    expect(formatMoney("-45.00", "BYN")).toBe(s(`${MINUS}45,00 BYN`));
    expect(formatMoney("-0.00", "BYN")).toBe(s("0,00 BYN"));
    expect(formatMoney("1240.00", "BYN", { showPlus: true })).toBe(s("+1 240,00 BYN"));
  });

  it("не теряет копейки на больших суммах (нет float)", () => {
    expect(formatMoney("90071992547409.99")).toBe(s("90 071 992 547 409,99"));
  });

  it("отказывается от сумм не по контракту", () => {
    expect(() => formatMoney("1,250.00")).toThrow(MoneyFormatError);
    expect(() => formatMoney("12.345")).toThrow(MoneyFormatError);
    expect(() => formatMoney("abc")).toThrow(MoneyFormatError);
  });
});

describe("formatIban", () => {
  it("делит на группы по четыре знака через обычный пробел", () => {
    expect(formatIban("BY97XUCB30130000000100010001")).toBe("BY97 XUCB 3013 0000 0001 0001 0001");
    expect(formatIban("by97 xucb 3013000000010001 0001")).toBe("BY97 XUCB 3013 0000 0001 0001 0001");
    expect(shortIban("BY97XUCB30130000000100010001")).toBe(`••${NBSP}0001`);
  });
});

describe("revealHidden", () => {
  it("делает видимыми символы, которые прячут или переворачивают текст", () => {
    const tricky = "ИП Ковалёв\u202Eвёлавок\u200B С. М.";
    const { text, hidden } = revealHidden(tricky);
    expect(hidden).toBe(2);
    expect(text).toBe(`ИП Ковалёв${HIDDEN_MARK}вёлавок${HIDDEN_MARK} С. М.`);
    expect(revealHidden("ООО «Белмебельторг»")).toEqual({ text: "ООО «Белмебельторг»", hidden: 0 });
  });
});

describe("formatDate", () => {
  it("дата без времени не сдвигается часовым поясом", () => {
    expect(formatDate("2026-11-20")).toBe("20.11.2026");
  });
  it("время — по Минску", () => {
    expect(formatDate("2026-11-20T23:30:00Z")).toBe("21.11.2026");
    expect(formatTime("2026-11-20T11:05:00Z")).toBe("14:05");
  });
});

import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api";
import { loadTalkSpending, talkMonth } from "./talkMonth";

const NOV = { from: "2026-11-01", to: "2026-11-30" };

describe("о каком месяце говорить", () => {
  it("01.12 без операций декабря — речь о ноябре целиком", () => {
    expect(talkMonth("2026-12-01", ["2026-11-30", "2026-10-28"])).toEqual(NOV);
    expect(talkMonth("2026-12-01", [])).toEqual(NOV);
  });

  it("01.12 с операцией — речь о декабре", () => {
    expect(talkMonth("2026-12-01", ["2026-12-01", "2026-11-30"])).toEqual({ from: "2026-12-01", to: "2026-12-01" });
  });

  it("25.11 — ноябрь по сегодня", () => {
    expect(talkMonth("2026-11-25", ["2026-11-24"])).toEqual({ from: "2026-11-01", to: "2026-11-25" });
  });

  it("январь: прошлый месяц — декабрь прошлого года; март — февраль по последний день", () => {
    expect(talkMonth("2027-01-01", [])).toEqual({ from: "2026-12-01", to: "2026-12-31" });
    expect(talkMonth("2027-03-01", [])).toEqual({ from: "2027-02-01", to: "2027-02-28" });
  });
});

describe("траты месяца разговора", () => {
  const bank = (count: (from: string) => number) => {
    const spending = vi.fn(async (_token: string, from: string, to: string) => ({ count: count(from), currency: "BYN", date_from: from, date_to: to, group_by: "category", total: "0.00" }));
    return { api: { money: { spending } } as unknown as Pick<Api, "money">, spending };
  };

  it("01.12 без операций: сумма и период — ноября", async () => {
    const { api } = bank((from) => (from === "2026-11-01" ? 12 : 0));
    const got = await loadTalkSpending(api, "t", "2026-12-01", ["2026-11-30"]);
    expect(got.period).toEqual(NOV);
    expect(got.report.date_from).toBe("2026-11-01");
  });

  it("01.12 с приходом, но без трат: операция есть — честный ноль декабря", async () => {
    const { api, spending } = bank(() => 0);
    const got = await loadTalkSpending(api, "t", "2026-12-01", ["2026-12-01"]);
    expect(got.period.from).toBe("2026-12-01");
    expect(spending).toHaveBeenCalledTimes(1);
  });

  it("в последних движениях декабря нет, но банк траты насчитал (другой счёт) — речь о декабре", async () => {
    const { api } = bank(() => 3);
    expect((await loadTalkSpending(api, "t", "2026-12-01", ["2026-11-30"])).period.from).toBe("2026-12-01");
  });

  it("25.11 — один запрос, ноябрь по сегодня", async () => {
    const { api, spending } = bank(() => 5);
    expect((await loadTalkSpending(api, "t", "2026-11-25", ["2026-11-24"])).period).toEqual({ from: "2026-11-01", to: "2026-11-25" });
    expect(spending).toHaveBeenCalledTimes(1);
  });
});
